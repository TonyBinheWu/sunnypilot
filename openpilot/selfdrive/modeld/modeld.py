#!/usr/bin/env python3
import os
os.environ['GMMU'] = '0' # for usbgpu fast loading, noop for qcom
from tinygrad.tensor import Tensor
import time
import threading
from pathlib import Path
import numpy as np
import openpilot.cereal.messaging as messaging
from openpilot.cereal import car, log
from openpilot.cereal.messaging import PubMaster, SubMaster
from msgq.visionipc import VisionIpcClient, VisionStreamType, VisionBuf
from opendbc.car.car_helpers import get_demo_car_params
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.common.runtime_diagnostics import RuntimeDiagnostics
from openpilot.common.driving_planner import active_planner_mode, camera_only
from openpilot.common.params import Params
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import config_realtime_process, DT_MDL
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper
from openpilot.selfdrive.car.nav_signal import pick_maneuver, route_go_ahead
from openpilot.selfdrive.controls.lib.desire_lib.boundary_observer import BoundaryObserver
from openpilot.selfdrive.controls.lib.desire_lib.tesla_turn import turn_signal_context
from openpilot.selfdrive.controls.lib.drive_helpers import get_accel_from_plan, smooth_value, get_curvature_from_plan
from openpilot.selfdrive.modeld.parse_model_outputs import Parser
from openpilot.selfdrive.modeld.compile_modeld import make_input_queues, WARP_INPUTS, POLICY_INPUTS
from openpilot.selfdrive.modeld.fill_model_msg import fill_model_msg, fill_driving_model_data, fill_pose_msg, PublishState
from openpilot.common.file_chunker import open_file_chunked
from openpilot.selfdrive.modeld.camera_sync import FrameMeta
from openpilot.selfdrive.modeld.camera_gap import CameraGapTrace
from openpilot.selfdrive.modeld.constants import ModelConstants, Plan
from openpilot.selfdrive.navigation.map_client import MapInput
from openpilot.selfdrive.navigation.helpers import route_instruction
from openpilot.selfdrive.modeld.lane_change_advisory import LaneChangeAdvisory
from openpilot.selfdrive.modeld.signal_shadow import ShadowClient
from openpilot.selfdrive.modeld.helpers import (action_model_identity, load_oob, modeld_pkl_path,
                                                refresh_usbgpu_device_cache, select_vision_streams, vision_camera_inputs, usbgpu_compiled_path,
                                                usbgpu_pcie_not_ready, usbgpu_present, wait_for_usbgpu_present)
from openpilot.selfdrive.modeld.tg_devices import get_tg_input_devices

PROCESS_NAME = "openpilot.selfdrive.modeld.modeld"
SEND_RAW_PRED = os.getenv('SEND_RAW_PRED')
SIMULATION = os.getenv('SIMULATION') == '1'

LAT_SMOOTH_SECONDS = 0.0
LONG_SMOOTH_SECONDS = 0.3
MIN_LAT_CONTROL_SPEED = 0.3
USBGPU_MODEL_LOAD_TIMEOUT = 120
USBGPU_DISCOVERY_GRACE_SECONDS = 5.0
USBGPU_DISCOVERY_POLL_INTERVAL = 0.1
USBGPU_INIT_ATTEMPTS = 6
USBGPU_PRECOMPILED_INIT_ATTEMPTS = 2
USBGPU_INIT_RETRY_INTERVAL = 2.0
USBGPU_TMUX_ERROR_REASON = "egpu_error"


def queue_usbgpu_error_tmux(params: Params, context: str) -> bool:
  """Request one tmux capture without replacing another pending diagnostic."""
  try:
    pending_reason = params.get("CarrotException")
    if isinstance(pending_reason, bytes):
      pending_reason = pending_reason.decode("utf-8", errors="ignore")
    if pending_reason in (None, ""):
      params.put("CarrotException", USBGPU_TMUX_ERROR_REASON)
      cloudlog.warning(f"queued {USBGPU_TMUX_ERROR_REASON} tmux capture: {context}")
      return True
    if pending_reason == USBGPU_TMUX_ERROR_REASON:
      return True
    cloudlog.warning(
      f"did not replace pending CarrotException={pending_reason!r} with "
      f"{USBGPU_TMUX_ERROR_REASON}: {context}"
    )
  except Exception:
    cloudlog.exception(f"failed to queue {USBGPU_TMUX_ERROR_REASON} tmux capture: {context}")
  return False


def get_lat_smooth_seconds_dynamic(model_output: dict[str, np.ndarray],
                                   base_lat_smooth_seconds: float) -> tuple[float, float, float]:
  if base_lat_smooth_seconds <= 0.0:
    return 0.0, 0.0, 0.0

  try:
    y_std_1s = float(model_output['plan_stds'][0, 10, Plan.POSITION, 1])
  except Exception:
    y_std_1s = 0.0

  extra_smooth_seconds = float(np.interp(y_std_1s, [0.15, 0.25], [0.0, base_lat_smooth_seconds * 2]))

  dynamic_lat_smooth_seconds = float(np.clip(base_lat_smooth_seconds + extra_smooth_seconds, 0.0, 0.60))

  return dynamic_lat_smooth_seconds, y_std_1s, extra_smooth_seconds


def get_action_from_model(model_output: dict[str, np.ndarray], prev_action: log.ModelDataV2.Action,
                          lat_action_t: float, long_action_t: float, v_ego: float, lat_smooth_seconds: float, vEgoStopping: float,
                          *, openpilot10: bool = False) -> log.ModelDataV2.Action:
  plan = model_output['plan'][0]
  desired_accel, should_stop, _, desired_velocity_now = get_accel_from_plan(plan[:,Plan.VELOCITY][:,0],
                                                   plan[:,Plan.ACCELERATION][:,0],
                                                   ModelConstants.T_IDXS,
                                                   action_t=long_action_t,
                                                   vEgoStopping=vEgoStopping)
  if 'action' not in model_output:
    #plan = model_output['plan'][0]
    #desired_accel, should_stop = get_accel_from_plan(plan[:,Plan.VELOCITY][:,0],
    #                                                 plan[:,Plan.ACCELERATION][:,0],
    #                                                 ModelConstants.T_IDXS,
    #                                                 action_t=long_action_t)
    desired_curvature = get_curvature_from_plan(plan[:,Plan.T_FROM_CURRENT_EULER][:,2],
                                                plan[:,Plan.ORIENTATION_RATE][:,2],
                                                ModelConstants.T_IDXS,
                                                v_ego,
                                                lat_action_t)
  else:
    desired_accel = model_output['action'][0,1]
    desired_curvature = model_output['action'][0,0] / (max(2.5, v_ego))**2
    if openpilot10:
      # Keep Carrot's earlier plan stop, and honor the 1.0 action hold before smoothing.
      should_stop = should_stop or bool(v_ego < .3 and desired_accel < .1)
  if '_sunny_curvature' in model_output and 'action' not in model_output:
    desired_curvature = float(model_output['_sunny_curvature'])
  desired_accel = smooth_value(desired_accel, prev_action.desiredAcceleration, LONG_SMOOTH_SECONDS)
  desired_velocity_now = smooth_value(desired_velocity_now, prev_action.desiredVelocity, LONG_SMOOTH_SECONDS)

  if v_ego > MIN_LAT_CONTROL_SPEED:
    desired_curvature = smooth_value(desired_curvature, prev_action.desiredCurvature, lat_smooth_seconds)
  else:
    desired_curvature = prev_action.desiredCurvature

  return log.ModelDataV2.Action(desiredCurvature=float(desired_curvature),
                                desiredAcceleration=float(desired_accel),
                                shouldStop=bool(should_stop),
                                desiredVelocity=float(desired_velocity_now))

class ModelState:
  prev_desire: np.ndarray  # for tracking the rising edge of the pulse

  def __init__(self, cam_w: int, cam_h: int, usbgpu: bool, pkl_path=None, *, enable_shadow=True):
    if usbgpu:
      from openpilot.selfdrive.modeld.compute_coordinator import owner
      owner.acquire('comma')
    input_devices = get_tg_input_devices(PROCESS_NAME, usbgpu)
    self.WARP_DEV, self.QUEUE_DEV = input_devices['WARP_DEV'], input_devices['QUEUE_DEV']
    pkl_path = pkl_path or modeld_pkl_path(usbgpu)
    self.key = Path(pkl_path).stem.removeprefix('big_driving_').removesuffix('_tinygrad') if usbgpu else 'cd210'
    jits = load_oob(open_file_chunked(pkl_path))
    metadata = jits['metadata']
    self.input_shapes = metadata['input_shapes']
    self.vision_input_names = [k for k in self.input_shapes if 'img' in k]
    self.output_slices = metadata['output_slices']

    self.prev_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    self.usbgpu = usbgpu
    self.workload = None
    if usbgpu:
      from tinygrad import Device
      from openpilot.selfdrive.modeld.gpu_workload import GpuWorkload
      self.workload = GpuWorkload(Device[self.QUEUE_DEV], metadata.get("model_checkpoint") or "USB driving model")

    self.frame_skip = ModelConstants.MODEL_RUN_FREQ // ModelConstants.MODEL_CONTEXT_FREQ
    self.input_queues, self.npy = make_input_queues(self.input_shapes, self.frame_skip, device=self.QUEUE_DEV)
    self.full_frames: dict[str, Tensor] = {}
    self._blob_cache: dict[int, Tensor] = {}
    self.parser = Parser()
    self.frame_buf_params = {k: get_nv12_info(cam_w, cam_h) for k in ('img', 'big_img')}
    self.run_policy = jits['run_policy']
    self.warp = jits[(cam_w,cam_h)]
    self.signal_shadow = None
    if enable_shadow and not usbgpu:
      self.enable_signal_shadow()

  def enable_signal_shadow(self):
    self.signal_shadow = ShadowClient.optional(modeld_pkl_path(False).parent / 'driving_supercombo.onnx')

  def slice_outputs(self, model_outputs: np.ndarray, output_slices: dict[str, slice]) -> dict[str, np.ndarray]:
    parsed_model_outputs = {k: model_outputs[np.newaxis, v] for k,v in output_slices.items()}
    return parsed_model_outputs

  def reset(self):
    # Returning from a recovered external model must not reuse old local history.
    self.prev_desire[:] = 0
    for array in self.npy.values():
      array[:] = 0
    for name, tensor in self.input_queues.items():
      if name.endswith('_q'):
        tensor._buffer().copyin(memoryview(bytearray(tensor.numel() * tensor.dtype.itemsize)))

  def run(self, bufs: dict[str, VisionBuf], transforms: dict[str, np.ndarray],
          inputs: dict[str, np.ndarray], prepare_only: bool) -> dict[str, np.ndarray] | None:
    workload_start = time.monotonic() if self.workload else 0.
    for key in bufs.keys():
      stride, y_height, uv_height, yuv_size = self.frame_buf_params[key]
      frame_data = np.frombuffer(bufs[key].data, dtype=np.uint8)
      if self.WARP_DEV.split(':', 1)[0] in ('CUDA', 'NV'):
        # VisionIPC buffers are host memory on discrete GPUs. from_blob would
        # incorrectly treat their address as a GPU pointer and fault.
        uv_offset = stride * y_height
        if len(frame_data) != yuv_size or bufs[key].stride != stride or bufs[key].uv_offset != uv_offset:
          # PC camera sources may provide tightly packed NV12. Convert them to
          # the Venus layout expected by the compiled model warp.
          src_stride = bufs[key].stride
          src_uv_offset = bufs[key].uv_offset
          packed_frame = np.zeros(yuv_size, dtype=np.uint8)
          src_y_height = min(bufs[key].height, src_uv_offset // src_stride)
          src_uv_height = min(bufs[key].height // 2, max(0, len(frame_data) - src_uv_offset) // src_stride)
          copy_width = min(bufs[key].width, src_stride, stride)
          src_y = frame_data[:src_stride * src_y_height].reshape(src_y_height, src_stride)
          src_uv = frame_data[src_uv_offset:src_uv_offset + src_stride * src_uv_height].reshape(src_uv_height, src_stride)
          dst_y = packed_frame[:uv_offset].reshape(y_height, stride)
          dst_uv = packed_frame[uv_offset:uv_offset + stride * uv_height].reshape(uv_height, stride)
          dst_y[:src_y_height, :copy_width] = src_y[:, :copy_width]
          dst_uv[:src_uv_height, :copy_width] = src_uv[:, :copy_width]
          frame_data = packed_frame
        self.full_frames[key] = Tensor(frame_data, device=self.WARP_DEV).realize()
      else:
        ptr = frame_data.ctypes.data
        # Integrated GPUs can access the VisionIPC ringbuffer directly.
        cache_key = (key, ptr)
        if cache_key not in self._blob_cache:
          self._blob_cache[cache_key] = Tensor.from_blob(ptr, (yuv_size,), dtype='uint8', device=self.WARP_DEV)
        self.full_frames[key] = self._blob_cache[cache_key]

    # Model decides when action is completed, so desire input is just a pulse triggered on rising edge
    inputs['desire_pulse'][0] = 0
    self.npy['desire'][:] = np.where(inputs['desire_pulse'] - self.prev_desire > .99, inputs['desire_pulse'], 0)
    self.prev_desire[:] = inputs['desire_pulse']
    self.npy['traffic_convention'][:] = inputs['traffic_convention']
    self.npy['action_t'][:] = inputs['action_t']
    self.npy['tfm'][:,:] = transforms['img'][:,:]
    self.npy['big_tfm'][:,:] = transforms['big_img'][:,:]

    warped = self.warp(**{k: self.input_queues[k] for k in WARP_INPUTS}, frame=self.full_frames['img'], big_frame=self.full_frames['big_img'])

    if prepare_only:
      return None

    outs, = self.run_policy(
      **{k: self.input_queues[k] for k in POLICY_INPUTS if k in self.input_queues}, warped=warped
    )
    model_output = outs.numpy()[0]
    shadow_payload = self.signal_shadow.capture(model_output, self.npy) if self.signal_shadow is not None else None
    if self.usbgpu and not np.all(np.isfinite(model_output)):
      raise RuntimeError("eGPU model output is not finite")
    outputs_dict = self.parser.parse_outputs(self.slice_outputs(model_output, self.output_slices))
    self.npy['prev_feat'][:] = model_output[self.output_slices['hidden_state']]

    if SEND_RAW_PRED:
      outputs_dict['raw_pred'] = model_output.copy()
    if shadow_payload is not None:
      outputs_dict['_signal_shadow'] = shadow_payload
    if self.workload:
      self.workload.completed(workload_start, time.monotonic())
    return outputs_dict


def main(demo=False):
  cloudlog.warning("modeld init")

  params = Params()
  from openpilot.common import sunny_models
  from openpilot.selfdrive.modeld.sunny_runner import SunnyModelState
  sunny_small, sunny_big = sunny_models.key_for(False, True), sunny_models.key_for(True, True)
  internal_primary = sunny_models.internal_primary(boot=True)
  lat2v_requested = sunny_big in sunny_models.ALPAMAYO_MODELS and not internal_primary
  usbgpu_pkl_path = None if lat2v_requested else usbgpu_compiled_path()
  if lat2v_requested:
    lat2v_installed = sunny_models.lat2v_ready(sunny_big)
  else:
    lat2v_installed = False
  lat2v_pending = lat2v_requested and not lat2v_installed and bool(sunny_models.lat2v_request())
  _compiled = lat2v_installed if lat2v_requested else bool(sunny_big or usbgpu_pkl_path is not None)
  _hardware_seen = params.get_bool("UsbGpuHardwareSeen")
  _present = usbgpu_present()
  if not internal_primary and not lat2v_requested and not _present and _compiled and _hardware_seen:
    cloudlog.warning(
      f"eGPU USB not present at modeld start; waiting up to {USBGPU_DISCOVERY_GRACE_SECONDS:.1f}s for SuperSpeed enumeration"
    )
    _present = wait_for_usbgpu_present(USBGPU_DISCOVERY_GRACE_SECONDS, USBGPU_DISCOVERY_POLL_INTERVAL)
    if _present:
      cloudlog.warning("eGPU USB enumerated during startup grace period")
    else:
      cloudlog.warning("eGPU USB still absent after startup grace period; using internal model")
  _startup_failed = params.get_bool("UsbGpuStartupFailed")
  # A remotely started car has ignition but may not power the eGPU. Do not load, or report
  # a fault, before the supply is on. Loading continues below once it is stable.
  egpu_waiting = False
  if not internal_primary and not lat2v_requested and _compiled and (_hardware_seen or _present) and not _startup_failed:
    from openpilot.selfdrive.modeld.egpu_power_wait import wait_for_supply
    egpu_supply = wait_for_supply(USBGPU_DISCOVERY_GRACE_SECONDS if _present else 0.)
    egpu_waiting = egpu_supply != 'on' or not _present
    if egpu_waiting:
      cloudlog.warning(f"eGPU supply {egpu_supply}; starting the internal model and waiting")
      if sunny_big:
        sunny_models.mark_load(True, None)
  lat2v = None
  if lat2v_requested:
    _startup_failed = not lat2v_installed and not lat2v_pending
    params.put_bool("UsbGpuStartupFailed", _startup_failed)
    if lat2v_installed and sunny_models.edge_shadow_only(sunny_big):
      sunny_models.mark_load(True, None)
      cloudlog.warning("Alpamayo C4 evaluation only until parked replay passes on this device")
    elif lat2v_installed:
      from openpilot.selfdrive.alpamayo.carrot import CarrotPlan
      lat2v = CarrotPlan(messaging, params)
    elif _startup_failed:
      sunny_models.mark_load(True, sunny_big)
    else:
      sunny_models.mark_load(True, None)
      cloudlog.warning("lat2v package preparation pending; starting the internal model")
  USBGPU = _present and _compiled and not _startup_failed and not egpu_waiting and not internal_primary and not lat2v_requested
  cloudlog.warning(f"usbgpu present: {_present}, compiled: {_compiled}, startup_failed: {_startup_failed}, requested: {USBGPU}")
  params.put_bool("UsbGpuPresent", _present)
  if _present or _compiled:
    params.put_bool("UsbGpuHardwareSeen", True)
  params.put_bool("UsbGpuCompiled", _compiled)
  params.put_bool("UsbGpuLoading", USBGPU)
  params.put_bool("UsbGpuActive", False)
  if lat2v is not None:
    lat2v.set_connected(_present)
  if _present and not lat2v_pending and (not _compiled or _startup_failed):
    queue_usbgpu_error_tmux(params, "USB present but eGPU model unavailable at startup")
  use_wide_camera = bool(params.get("UseWideCamera", return_default=True))

  config_realtime_process(7, 54)

  # visionipc clients
  while True:
    available_streams = VisionIpcClient.available_streams("camerad", block=False)
    vipc_client_main_stream, use_extra_client = select_vision_streams(
      available_streams,
      VisionStreamType.VISION_STREAM_ROAD,
      VisionStreamType.VISION_STREAM_WIDE_ROAD,
      use_wide_camera,
    )
    if vipc_client_main_stream is not None:
      break
    time.sleep(.1)

  main_wide_camera = vipc_client_main_stream == VisionStreamType.VISION_STREAM_WIDE_ROAD
  vipc_client_main = VisionIpcClient("camerad", vipc_client_main_stream, True)
  vipc_client_extra = VisionIpcClient("camerad", VisionStreamType.VISION_STREAM_WIDE_ROAD, False)
  cloudlog.warning(f"vision stream set up, use_wide_camera: {use_wide_camera}, main_wide_camera: {main_wide_camera}, use_extra_client: {use_extra_client}")

  while not vipc_client_main.connect(False):
    time.sleep(0.1)
  while use_extra_client and not vipc_client_extra.connect(False):
    time.sleep(0.1)

  cloudlog.warning(f"connected main cam with buffer size: {vipc_client_main.buffer_len} ({vipc_client_main.width} x {vipc_client_main.height})")
  if use_extra_client:
    cloudlog.warning(f"connected extra cam with buffer size: {vipc_client_extra.buffer_len} ({vipc_client_extra.width} x {vipc_client_extra.height})")

  st = time.monotonic()
  cloudlog.warning("loading model")
  from openpilot.common import internal_models
  from openpilot.selfdrive.modeld.internal_model_warmup import prepare_c4_stock_standby, warm_internal_model_from_camera

  def read_car_params():
    return get_demo_car_params() if demo else messaging.log_from_bytes(params.get("CarParams", block=True), car.CarParams)

  def prepare_selected_internal(*, warm_selected=False):
    small_model = None
    stock_standby = ModelState(vipc_client_main.width, vipc_client_main.height, False, enable_shadow=False)
    try:
      if sunny_models.requires_camera_pair(sunny_small) and (main_wide_camera or not use_extra_client):
        raise ValueError("Selected model requires separate road and wide cameras")
      small_model = SunnyModelState(vipc_client_main.width, vipc_client_main.height, sunny_small)
      warm_internal_model_from_camera(stock_standby, vipc_client_main)
      if warm_selected:
        warm_internal_model_from_camera(small_model, vipc_client_main)
      sunny_models.mark_load(False, None)
    except Exception:
      cloudlog.exception('Selected sunnypilot model unavailable, using CD210')
      sunny_models.mark_load(False, sunny_small)
      if small_model is not None:
        small_model.close()
      small_model = stock_standby
      if warm_selected:
        warm_internal_model_from_camera(stock_standby, vipc_client_main)
    return small_model, stock_standby

  def prepare_device_model(*, enable_shadow):
    choice = internal_models.active()
    if choice != 'cd210':
      try:
        selected = ModelState(vipc_client_main.width, vipc_client_main.height, False, internal_models.artifact(choice, '.pkl'),
                              enable_shadow=False)
        selected.key = choice
        return selected
      except Exception:
        cloudlog.exception("Unable to load selected internal model; falling back to CD210")
        try:
          internal_models.record('cd210', True)
        except OSError:
          cloudlog.exception('Unable to save internal model fallback status')
    return ModelState(vipc_client_main.width, vipc_client_main.height, False, enable_shadow=enable_shadow)

  CP = None
  stock_standby = None
  prepared_standby = None
  model = None
  usbgpu_model_loaded = False
  if USBGPU:
    usbgpu_model = None
    precompiled = not sunny_big and usbgpu_pkl_path.name == 'model.pkl' and (usbgpu_pkl_path.parent / 'installed.json').is_file()
    # Repeatedly reloading the same large PKL cannot repair a persistently down
    # PCIe link. One retry allows delayed readiness, then start the internal model.
    init_attempts = USBGPU_PRECOMPILED_INIT_ATTEMPTS if precompiled else USBGPU_INIT_ATTEMPTS

    load_reason = 'unknown'
    load_error = None

    def load_usbgpu_model():
      nonlocal usbgpu_model, load_reason, load_error
      for attempt in range(1, init_attempts + 1):
        try:
          if sunny_big:
            if sunny_models.requires_camera_pair(sunny_big) and (main_wide_camera or not use_extra_client):
              raise ValueError("Selected model requires separate road and wide cameras")
            usbgpu_model = SunnyModelState(vipc_client_main.width, vipc_client_main.height, sunny_big)
          elif precompiled:
            from openpilot.selfdrive.modeld.precompiled_runner import PrecompiledModelState
            usbgpu_model = PrecompiledModelState(vipc_client_main.width, vipc_client_main.height, usbgpu_pkl_path)
          else:
            usbgpu_model = ModelState(vipc_client_main.width, vipc_client_main.height, True, usbgpu_pkl_path)
          return
        except Exception as exc:
          if usbgpu_pcie_not_ready(exc) and attempt < init_attempts:
            cloudlog.warning(f"eGPU PCIe link not ready; retrying ({attempt}/{init_attempts}): {exc!r}")
            time.sleep(USBGPU_INIT_RETRY_INTERVAL)
            refresh_usbgpu_device_cache()
            continue
          load_reason, load_error = sunny_models.failure_code(exc), exc
          cloudlog.exception("eGPU model load failed")
          queue_usbgpu_error_tmux(params, "model load failed")
          return

    # Both guarded workers have periodic SMU/PPT reads. Do not leave the
    # warmed owner idle waiting for fallback compilation or fingerprinting.
    if sunny_big == sunny_models.op10.SPRINGBOK or sunny_models.is_etcw(sunny_big):
      if sunny_small:
        prepared_standby, stock_standby = prepare_selected_internal(warm_selected=True)
      else:
        prepared_standby = prepare_device_model(enable_shadow=False)
        warm_internal_model_from_camera(prepared_standby, vipc_client_main)
      CP = read_car_params()
      cloudlog.warning("Chestnut standby %s and CarParams ready at %.3fs", prepared_standby.key, time.monotonic() - st)

    loader = threading.Thread(target=load_usbgpu_model, name="usbgpu-model-loader", daemon=True)
    deadline = time.monotonic() + USBGPU_MODEL_LOAD_TIMEOUT
    loader.start()
    if precompiled and not sunny_small and internal_models.active() == 'cd210':
      try:
        prepared_standby = prepare_c4_stock_standby(vipc_client_main, usbgpu_pkl_path, ModelState)
        if prepared_standby is not None:
          cloudlog.warning("C4 internal standby ready during eGPU load at %.3fs", time.monotonic() - st)
      except Exception:
        cloudlog.exception("C4 standby preparation deferred until external load completes")
    loader.join(max(0., deadline - time.monotonic()))
    if loader.is_alive():
      cloudlog.error(f"eGPU model load timed out after {USBGPU_MODEL_LOAD_TIMEOUT}s")
      if sunny_big:
        sunny_models.mark_load(True, sunny_big, stage="load", reason="timeout")
      queue_usbgpu_error_tmux(params, "model load timed out")
      params.put_bool("UsbGpuStartupFailed", True)
      params.put_bool("UsbGpuLoading", False)
      # A Python thread cannot be stopped safely. Terminate modeld so the
      # process restart releases every tinygrad/libusb resource, then use the
      # internal model for the rest of this ignition cycle.
      raise RuntimeError("eGPU model loader did not terminate")
    model = usbgpu_model
    if sunny_big:
      sunny_models.mark_load(True, sunny_big if model is None else None, stage="load", reason=load_reason)
    if model is None:
      from openpilot.selfdrive.modeld.egpu_power_wait import load_can_wait
      egpu_waiting = load_can_wait(load_error, usbgpu_pkl_path if precompiled else None)
      if egpu_waiting and sunny_big:
        sunny_models.mark_load(True, None)
      params.put_bool("UsbGpuStartupFailed", not egpu_waiting)
    usbgpu_model_loaded = model is not None
    params.put_bool("UsbGpuActive", usbgpu_model_loaded)

  # Keep the internal-GPU model ready so a USB disconnect or runtime error does
  # not take modeld down while driving.
  phase_start = time.monotonic()
  # A standby model must not spawn a separate experimental ONNX observer that
  # receives no live samples. Keep standby inference/warmup and fallback intact;
  # optional comparison remains available when internal inference starts active.
  small_model = prepared_standby
  if small_model is None:
    if sunny_small:
      small_model, stock_standby = prepare_selected_internal()
    else:
      small_model = prepare_device_model(enable_shadow=not usbgpu_model_loaded)
  elif not usbgpu_model_loaded and not sunny_small and small_model.key == 'cd210':
    small_model.enable_signal_shadow()
  if usbgpu_model_loaded and prepared_standby is None:
    warm_internal_model_from_camera(small_model, vipc_client_main)
  cloudlog.warning("model startup internal model: %.3fs, loaded=%s", time.monotonic() - phase_start, small_model is not None)
  if model is None:
    model = small_model
  # Keep the existing eGPU selection unchanged. A separate USB owner handles
  # external computers and late server startup through the selected Jetlink model.
  if not USBGPU and not internal_primary and not lat2v_requested and os.path.isfile('/AGNOS'):
    phase_start = time.monotonic()
    adapter_ready = False
    try:
      from openpilot.selfdrive.modeld.jetlink.model import JoiningModel
      model = JoiningModel(model, vipc_client_main.width, vipc_client_main.height)
      adapter_ready = True
    except Exception:
      cloudlog.exception('Jetlink camera adapter unavailable; retaining internal model')
    cloudlog.warning("model startup Jetlink wrapper: %.3fs, created=%s", time.monotonic() - phase_start, adapter_ready)
  # Loading is not complete until the first model result is published. The
  # first eGPU execution can spend several seconds initializing queues/kernels
  # after the PKL has loaded; clearing this here causes a false commIssue while
  # modelV2 and its downstream services are still waiting for their first data.
  usbgpu_startup_pending = usbgpu_model_loaded
  egpu_recovery = None
  internal_needs_reset = False
  egpu_reload = None
  voltage_recovery = None
  if usbgpu_model_loaded and precompiled or egpu_waiting:
    from openpilot.selfdrive.modeld.egpu_power_wait import ParkedReload
    from openpilot.selfdrive.modeld.egpu_recovery import EgpuRecovery, background_capable
    try:
      if not egpu_waiting:
        egpu_recovery = EgpuRecovery(usbgpu_pkl_path, vipc_client_main.width, vipc_client_main.height)
      elif not sunny_big and background_capable(usbgpu_pkl_path):
        egpu_recovery = EgpuRecovery(usbgpu_pkl_path, vipc_client_main.width, vipc_client_main.height)
        egpu_recovery.await_supply()
      else:
        egpu_reload = ParkedReload()
    except Exception:
      cloudlog.exception('eGPU background recovery unavailable')
  if not usbgpu_startup_pending and lat2v is None:
    params.put_bool("UsbGpuLoading", False)
  cloudlog.warning(f"models loaded in {time.monotonic() - st:.1f}s, modeld starting")

  # messaging
  pm = PubMaster(["modelV2", "drivingModelData", "cameraOdometry"])
  sm = SubMaster(["deviceState", "carState", "roadCameraState", "liveCalibration", "driverMonitoringState", "carControl",
                  "selfdriveState", "livePose", "liveDelay", "carrotMan", "radarState", "navInstructionCarrot", "navRoute", "mapRenderState",
                  "navInstruction", "customReservedRawData1"])

  publish_state = PublishState()
  params = Params()

  # setup filter to track dropped frames
  frame_dropped_filter = FirstOrderFilter(0., 10., 1. / ModelConstants.MODEL_RUN_FREQ)
  frame_id = 0
  last_vipc_frame_id = 0
  run_count = 0

  model_transform_main = np.zeros((3, 3), dtype=np.float32)
  model_transform_extra = np.zeros((3, 3), dtype=np.float32)
  live_calib_seen = False
  buf_main, buf_extra = None, None
  meta_main = FrameMeta()
  meta_extra = FrameMeta()


  if CP is None:
    CP = read_car_params()
  cloudlog.info("modeld got CarParams: %s", CP.brand)

  # TODO this needs more thought, use .2s extra for now to estimate other delays
  # TODO Move smooth seconds to action function
  lat_delay = CP.steerActuatorDelay + .2 + LAT_SMOOTH_SECONDS
  long_delay = CP.longitudinalActuatorDelay + LONG_SMOOTH_SECONDS
  prev_action = log.ModelDataV2.Action()

  from opendbc.car.hyundai.values import HyundaiFlags
  from opendbc.car.tesla.values import TeslaFlags
  from openpilot.selfdrive.car.voice_indicator import native_indicator
  # The camera-only profile leaves lane changes to the driver. A neutral
  # desire prevents radar-assisted maneuvers from feeding the next model frame.
  vision_only = camera_only(active_planner_mode(CP, params))
  from openpilot.selfdrive.controls.lib.desire_lib.corner_traffic import CornerTraffic, supported as corner_traffic_supported
  corner_traffic = CornerTraffic() if not vision_only and corner_traffic_supported(CP, params.get_int('EnableCornerRadar')) else None
  from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import RearGuard, supported as rear_guard_supported
  rear_guard = RearGuard() if not vision_only and rear_guard_supported(CP) else None
  corner_sm = SubMaster(['liveTracks']) if corner_traffic is not None or rear_guard is not None else None
  from openpilot.selfdrive.modeld.sunny_context import speed_input
  widths = {getattr(candidate, 'speed_width', 0) for candidate in (model, small_model)}
  speed_sm = None
  if any(widths):
    services = ['navInstructionCarrot', 'navInstruction']
    if 162 in widths and not vision_only:
      services.append('liveTracks')
    speed_sm = SubMaster(services)
  DH = DesireHelper(fingerprint=CP.carFingerprint, native_voice_signal=native_indicator(CP) is not None,
                    tesla_auto_signals=CP.brand == "tesla" and bool(CP.flags & TeslaFlags.AUTO_TURN_SIGNALS),
                    boundary_indicator_supported=CP.carFingerprint == 'HYUNDAI_IONIQ_5_PE',
                    route_lamps=CP.brand == 'hyundai' and bool(CP.flags & HyundaiFlags.CANFD_BLINKER_KICK) and not CP.passive)
  boundary_observer = BoundaryObserver(cloudlog.event) if DH.boundary_indicator_supported else None
  route_lit, route_lit_time, route_side = "", 0., None  # our nav signal (customReservedRawData1)
  nav_input = MapInput()
  lane_advisory = LaneChangeAdvisory()


  frame = 0
  custom_lat_delay = 0.0
  lat_smooth_seconds = LAT_SMOOTH_SECONDS
  vEgoStopping = CP.vEgoStopping
  camera_yaw_trim_deg = params.get_float("CameraYawTrimDeg") * 0.01
  lat_delay_dynamic = lat_smooth_seconds
  diagnostics = RuntimeDiagnostics('modeld', cloudlog.event)
  camera_gap = CameraGapTrace(cloudlog.event)
  while True:
    loop_start, cpu_start = time.monotonic(), time.thread_time()
    frame += 1
    if frame % 100 == 0:
      custom_lat_delay = params.get_float("SteerActuatorDelay") * 0.01
      lat_smooth_seconds = params.get_float("LatSmoothSec") * 0.01
      camera_yaw_trim_deg = params.get_float("CameraYawTrimDeg") * 0.01
      # eGPU power follows ignition on the vehicle. Keep UI state current when
      # the shared USB hub is connected or removed after modeld starts.
      usbgpu_present_now = usbgpu_present()
      if lat2v is not None:
        lat2v.set_connected(usbgpu_present_now)
      params.put_bool_nonblocking("UsbGpuPresent", usbgpu_present_now)
      if usbgpu_present_now:
        params.put_bool_nonblocking("UsbGpuHardwareSeen", True)
      params.put_bool_nonblocking("UsbGpuCompiled", lat2v_installed if lat2v_requested else bool(sunny_big or usbgpu_compiled_path() is not None))

    frames = camera_gap.receive(vipc_client_main, vipc_client_extra if use_extra_client else None)
    if frames is None:
      cloudlog.debug("camera pair unavailable or out of sync")
      continue
    buf_main, meta_main, buf_extra, meta_extra = frames

    camera_ready = time.monotonic()
    sm.update(0)
    if hasattr(model, 'update'):
      model.update(sm, meta_main)
    desire = DH.desire
    is_rhd = sm["driverMonitoringState"].isRHD
    frame_id = sm["roadCameraState"].frameId
    v_ego = max(sm["carState"].vEgo, 0.)
    #lat_delay = sm["liveDelay"].lateralDelay + LAT_SMOOTH_SECONDS
    if sm.updated["liveCalibration"] and sm.seen['roadCameraState'] and sm.seen['deviceState']:
      device_from_calib_euler = np.array(sm["liveCalibration"].rpyCalib, dtype=np.float32)

      calib_done = sm["liveCalibration"].calStatus == log.LiveCalibrationData.Status.calibrated
      applied_yaw_trim_deg = camera_yaw_trim_deg if calib_done else 0.0

      if applied_yaw_trim_deg != 0.0:
        device_from_calib_euler[2] -= np.radians(applied_yaw_trim_deg)

      dc = DEVICE_CAMERAS[(str(sm['deviceState'].deviceType), str(sm['roadCameraState'].sensor))]
      model_transform_main = get_warp_matrix(device_from_calib_euler, dc.ecam.intrinsics if main_wide_camera else dc.fcam.intrinsics, False).astype(np.float32)
      has_wide_camera = use_extra_client or main_wide_camera
      model_transform_extra = get_warp_matrix(device_from_calib_euler, dc.ecam.intrinsics if has_wide_camera else dc.fcam.intrinsics, True).astype(np.float32)
      live_calib_seen = True

    traffic_convention = np.zeros(2)
    traffic_convention[int(is_rhd)] = 1

    vec_desire = np.zeros(ModelConstants.DESIRE_LEN, dtype=np.float32)
    if desire >= 0 and desire < ModelConstants.DESIRE_LEN:
      vec_desire[desire] = 1

    # tracked dropped frames
    vipc_dropped_frames = max(0, meta_main.frame_id - last_vipc_frame_id - 1)
    frames_dropped = frame_dropped_filter.update(min(vipc_dropped_frames, 10))
    if run_count < 10: # let frame drops warm up
      frame_dropped_filter.x = 0.
      frames_dropped = 0.
    run_count = run_count + 1

    frame_drop_ratio = frames_dropped / (1 + frames_dropped)
    prepare_only = vipc_dropped_frames > 0
    if prepare_only and run_count == 1 and last_vipc_frame_id == 0:
      cloudlog.info("Initial camera frame %d, priming model history", meta_main.frame_id)
    elif prepare_only:
      cloudlog.error(f"camera dropped {vipc_dropped_frames} frames; advancing model history")

    bufs = {name: buf_extra if 'big' in name else buf_main for name in model.vision_input_names}
    transforms = {name: model_transform_extra if 'big' in name else model_transform_main for name in model.vision_input_names}
    frame_delay = DT_MDL # compensate for time passed since the frame was captured: current_time - timestamp_eof is 50ms on average
    action_delay = DT_MDL / 2 # middle of the interval between model output (current state) and next frame (expected state)
    lat_action_t = lat_delay_dynamic + frame_delay + action_delay
    long_action_t = long_delay + frame_delay + action_delay
    policy_lat_delay = lat_delay_dynamic if custom_lat_delay > 0 or (sm.valid['liveDelay'] and sm.alive['liveDelay']) else lat_delay
    inputs: dict[str, np.ndarray] = {
      'desire_pulse': vec_desire,
      'traffic_convention': traffic_convention,
      'action_t': np.array([lat_action_t, long_action_t], dtype=np.float32),
      'lateral_control_params': np.array([v_ego, policy_lat_delay], dtype=np.float32),
    }

    inputs.update(nav_input.update(model, sm, v_ego))

    inference_started = time.monotonic()
    mt1 = time.perf_counter()
    camera_age_at_run_ms = (inference_started - meta_main.timestamp_eof * 1e-9) * 1000
    inference_cpu_start = time.thread_time()
    try:
      if speed_sm is not None and (width := getattr(getattr(model, 'small', model), 'speed_width', 0)):
        speed_sm.update(0)
        inputs['speed_limit'] = speed_input(speed_sm, time.monotonic_ns(), width, vision_only=vision_only)
      model_output = model.run(bufs, transforms, inputs, prepare_only)
    except Exception as exc:
      if isinstance(small_model, SunnyModelState) and (model is small_model or getattr(model, 'small', None) is small_model):
        sunny_models.mark_load(False, sunny_small)
        if model is small_model:
          model = stock_standby
        else:
          model.small = stock_standby
        small_model = stock_standby
        run_count, last_vipc_frame_id = 0, meta_main.frame_id
        continue
      if isinstance(model, SunnyModelState) and sunny_big:
        sunny_models.mark_load(True, sunny_big, stage="inference", reason=sunny_models.failure_code(exc),
                               before_first_output=usbgpu_startup_pending, inference_elapsed_ms=round((time.monotonic() - inference_started) * 1000))
      if not params.get_bool("UsbGpuActive") or small_model is None:
        raise
      cloudlog.exception("eGPU model failed, falling back to internal GPU")
      queue_usbgpu_error_tmux(params, "runtime model execution failed")
      params.put_bool("UsbGpuActive", False)
      params.put_bool("UsbGpuStartupFailed", True)
      params.put_bool("UsbGpuLoading", False)
      usbgpu_startup_pending = False
      model = small_model
      if internal_needs_reset:
        model.reset()
        internal_needs_reset = False
      if egpu_recovery is not None:
        try:
          egpu_recovery.failed(exc)
        except Exception:
          cloudlog.exception('eGPU recovery could not be armed')
          egpu_recovery = None
      else:
        log_event('retry_stopped', reason='background recovery unavailable', retry=False, active_model='internal')
      run_count = 0
      # The failed USB wait can outlive this camera buffer by a second. Receive
      # a fresh synchronized pair before running/publishing the internal model.
      # Account for the consumed failed frame; the next frame still performs
      # the ordinary dropped-frame catch-up when required.
      last_vipc_frame_id = meta_main.frame_id
      continue
    mt2 = time.perf_counter()
    inference_cpu_ms = (time.thread_time() - inference_cpu_start) * 1000
    model_execution_time = mt2 - mt1
    inference_backend, inference_usbgpu = type(model).__name__, model.usbgpu

    if model_output is not None:
      shadow_payload = model_output.pop('_signal_shadow', None)
      if shadow_payload is not None:
        shadow_client, shadow_sample = shadow_payload
        shadow_client.submit(shadow_sample, meta_main.frame_id, meta_extra.frame_id, meta_main.timestamp_eof)
      modelv2_send = messaging.new_message('modelV2')
      drivingdata_send = messaging.new_message('drivingModelData')
      posenet_send = messaging.new_message('cameraOdometry')

      lat_smooth_seconds_dynamic, y_std_1s, lat_smooth_extra = get_lat_smooth_seconds_dynamic(
          model_output,
          lat_smooth_seconds,
        )
      if custom_lat_delay > 0.0:
        lat_delay_dynamic = custom_lat_delay + lat_smooth_seconds_dynamic
      else:
        lat_delay_dynamic = sm["liveDelay"].lateralDelay + lat_smooth_seconds_dynamic

      action = get_action_from_model(model_output, prev_action, lat_action_t, long_action_t, v_ego, lat_smooth_seconds_dynamic, vEgoStopping,
                                     openpilot10=action_model_identity(model, 0)[1] in sunny_models.op10.MODELS)
      prev_action = action
      fill_model_msg(modelv2_send, model_output, action,
                     publish_state, meta_main.frame_id, meta_extra.frame_id, frame_id,
                     frame_drop_ratio, meta_main.timestamp_eof, model_execution_time, live_calib_seen)

      if lat2v is not None:
        lat2v.update(sm, modelv2_send, action, policy_lat_delay + action_delay,
                     long_delay + action_delay, vEgoStopping, DH.near_radar_enabled)
      modelv2_send.modelV2.visionCameraInputs = vision_camera_inputs(bufs, main_wide_camera, use_extra_client)
      modelv2_send.modelV2.visionCompute = 'usbGpu' if inference_usbgpu else 'nonUsb'
      modelv2_send.modelV2.actionModelSource, modelv2_send.modelV2.actionModelId = action_model_identity(
        model, modelv2_send.modelV2.alpamayoQueryMonoTime)

      desire_state = modelv2_send.modelV2.meta.desireState
      l_lane_change_prob = desire_state[log.Desire.laneChangeLeft]
      r_lane_change_prob = desire_state[log.Desire.laneChangeRight]
      lane_change_prob = l_lane_change_prob + r_lane_change_prob
      indicator_now = time.monotonic()
      indicator_valid = modelv2_send.valid and all(
        sm.valid[k] and sm.alive[k] and 0 <= indicator_now-sm.recv_time[k] < .35
        for k in ('carState', 'carControl'))
      turn_hold_allowed, turn_pose = False, None
      pose = sm['livePose']
      indicator_yaw_rate = (pose.angularVelocityDevice.z if sm.valid['livePose'] and sm.alive['livePose'] and
                            0 <= indicator_now-sm.recv_time['livePose'] < .2 and pose.inputsOK and pose.sensorsOK and
                            0 <= time.clock_gettime_ns(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC)) -
                            sm.logMonoTime['livePose'] < 200_000_000 and
                            pose.posenetOK and pose.angularVelocityDevice.valid else None)
      if DH.tesla_auto_signals:
        turn_hold_allowed, turn_pose = turn_signal_context(sm, sm['carState'], indicator_now,
          time.clock_gettime_ns(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC)),
          not sm['carControl'].latActive and params.get_bool("AlwaysLateral"))
        turn_hold_allowed &= indicator_valid
      radar_turn_sides = None
      if not vision_only and DH.near_radar_enabled and 0 < v_ego <= 15/3.6:
        from openpilot.selfdrive.controls.lib.near_radar import boot_time_ns, occupied_side
        radar_now = boot_time_ns()
        radar_turn_sides = {s: occupied_side(sm, s, radar_now) for s in ('left', 'right')}
      if not vision_only:
        if corner_sm is not None:
          corner_sm.update(0)
          now_ns = time.clock_gettime_ns(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))
          tracks_good = (indicator_valid and sm['carState'].canValid and not sm['carState'].canTimeout and
                         corner_sm.valid['liveTracks'] and corner_sm.alive['liveTracks'])
          if corner_traffic is not None:
            DH.left.corner_clear, DH.right.corner_clear = corner_traffic.update(
              corner_sm['liveTracks'], corner_sm.logMonoTime['liveTracks'], now_ns, tracks_good)
          if rear_guard is not None:
            try:
              if DH.rear_guard_enabled:
                rear_guard.update(corner_sm['liveTracks'] if tracks_good else None, corner_sm.logMonoTime['liveTracks'] * 1e-9,
                                  v_ego, sm['carState'].steeringAngleDeg, now_ns * 1e-9, jam=bool(DH.merge))
              else:
                rear_guard.reset()
            except Exception:  # the driving model goes on without
              cloudlog.exception('rear guard')
              rear_guard.reset()
            DH.left.coming, DH.right.coming = rear_guard.left, rear_guard.right
        try:
          if sm.updated['customReservedRawData1']:
            # Shared with the xiaoge blindspot-source JSON: only b"left"/b"right"/b"" count.
            payload = bytes(sm['customReservedRawData1'])
            route_lit = payload.decode() if payload in (b'left', b'right', b'') else ""
            route_lit_time = sm.recv_time['customReservedRawData1']
          cs_route = sm['carState']
          route_side = route_go_ahead(route_lit, indicator_now - route_lit_time,
                                      pick_maneuver(sm, indicator_now), v_ego,
                                      sm['carControl'].latActive,
                                      bool(cs_route.leftBlinker or cs_route.rightBlinker or cs_route.blinkerLever),
                                      route_side)
          route_lamp = route_lit if indicator_now - route_lit_time < .5 else None
        except Exception:
          route_side = route_lamp = None
        DH.update(sm['carState'], modelv2_send.modelV2, sm['carControl'].latActive, lane_change_prob, sm['carrotMan'], sm['radarState'],
                  indicator_valid=indicator_valid, indicator_curvature=sm['carControl'].actuators.curvature,
                  indicator_yaw_rate=indicator_yaw_rate,
                  assistant_valid=indicator_valid and sm.valid['radarState'] and sm.alive['radarState'] and
                  0 <= indicator_now-sm.recv_time['radarState'] < .35,
                  turn_hold_allowed=turn_hold_allowed, turn_pose=turn_pose, radar_turn_sides=radar_turn_sides,
                  small_model=not inference_usbgpu, route_signal=route_side,
                  route_lit=route_lamp)
      modelv2_send.modelV2.meta.laneChangeState = DH.lane_change_state
      modelv2_send.modelV2.meta.laneChangeDirection = DH.lane_change_direction
      modelv2_send.modelV2.meta.desireLog = DH.desireLog #carrot
      modelv2_send.modelV2.meta.laneChangeBlinkerHold = DH.blinker_hold_direction
      modelv2_send.modelV2.meta.leverTurn = DH.lever_turn
      modelv2_send.modelV2.meta.autoTurnSignal = DH.auto_turn_signal
      modelv2_send.modelV2.meta.autoTurnSignalLaneChange = DH.auto_turn_signal_lane_change
      modelv2_send.modelV2.meta.assistantLaneSignalId = DH.assistant_lane.signal_id
      modelv2_send.modelV2.meta.assistantLaneSignalRoute = DH.assistant_lane.signal_route
      modelv2_send.modelV2.meta.autoTurnSignalDirection = DH.auto_signal_direction
      modelv2_send.modelV2.meta.autoTurnSignalRequestId = DH.auto_signal_request_id
      modelv2_send.modelV2.meta.manualLaneIndicator = DH.boundary_indicator.request_direction
      modelv2_send.modelV2.meta.manualLaneIndicatorMonoTime = int(DH.boundary_indicator.request_time * 1e9)
      observation = DH.model_indicator.active
      modelv2_send.modelV2.meta.observedIndicator = observation.direction if observation else 0
      modelv2_send.modelV2.meta.observedIndicatorMonoTime = int(DH.model_indicator.request_time * 1e9)
      modelv2_send.modelV2.meta.observedIndicatorSource = DH.model_indicator.reason
      modelv2_send.modelV2.meta.indicatorIsolationMask = DH.boundary_indicator.blocked
      modelv2_send.modelV2.meta.indicatorJournalMonoTime = int(DH.indicator_journal_time * 1e9)
      preparation = DH.model_indicator.candidate
      if preparation and not (DH.model_path_indicator_enabled if preparation[1] == 'model_path' else DH.model_desire_indicator_enabled):
        preparation = None
      if DH.boundary_indicator_enabled and DH.boundary_indicator.episode:
        preparation = (DH.boundary_indicator.episode['direction'], 'manual')
      if DH.manual_turn_indicator_enabled and DH.model_indicator.manual_turn.candidate:
        preparation = DH.model_indicator.manual_turn.candidate
      # Independent display metadata: AutoBlinkerControl/lamp permissions do not
      # gate advance notices, and these fields are never signal/desire requests.
      advisory = lane_advisory.update(indicator_now, modelv2_send.modelV2, sm['carState'],
        valid=indicator_valid and DH.lane_change_state == log.LaneChangeState.off,
        lateral_active=sm['carControl'].latActive,
        curvature=sm['carControl'].actuators.curvature,
        navigation=route_instruction(sm, int(indicator_now * 1e9), v_ego))
      if preparation is None:
        preparation = advisory
      if DH.lane_change_state == log.LaneChangeState.preLaneChange and DH.next_lane_change:
        preparation = (DH.lane_change_direction, 'lane_waiting_driver')
      if (indicator_valid and DH.lane_notice_direction and 0 <= indicator_now-DH.lane_notice_at < 2 and
          DH.lane_change_state in (log.LaneChangeState.off, log.LaneChangeState.preLaneChange)):
        preparation = (DH.lane_notice_direction, DH.lane_notice_source)
      show_preparation = preparation and (not observation or preparation[1].startswith('lane_'))
      modelv2_send.modelV2.meta.indicatorPrepareDirection = preparation[0] if show_preparation else 0
      modelv2_send.modelV2.meta.indicatorPrepareSource = preparation[1] if show_preparation else ''
      if boundary_observer is not None:
        # Read-only experiment: independent of navigation freshness, no request/desire assignment.
        boundary_observer.observe(indicator_now, sm['carState'], modelv2_send.modelV2,
          enabled=DH.boundary_indicator_enabled,
          valid=modelv2_send.valid and sm.valid['carState'] and sm.alive['carState'] and
                0 <= indicator_now-sm.recv_time['carState'] < .35,
          busy=DH.lane_change_state in (log.LaneChangeState.laneChangeStarting, log.LaneChangeState.laneChangeFinishing),
          legacy_direction=DH.boundary_indicator.request_direction)

      drivingdata_send.drivingModelData.meta.laneChangeState = DH.lane_change_state
      drivingdata_send.drivingModelData.meta.laneChangeDirection = DH.lane_change_direction

      modelv2_send.modelV2.meta.laneWidthLeft = float(DH.left.lane_width)
      modelv2_send.modelV2.meta.laneWidthRight = float(DH.right.lane_width)
      modelv2_send.modelV2.meta.distanceToRoadEdgeLeft = float(DH.left.dist_to_edge)
      modelv2_send.modelV2.meta.distanceToRoadEdgeRight = float(DH.right.dist_to_edge)
      modelv2_send.modelV2.meta.desire = DH.desire
      modelv2_send.modelV2.meta.laneChangeProb = DH.lane_change_ll_prob
      # Retain the wire field for older log/replay readers; this limiter is retired.
      modelv2_send.modelV2.meta.modelTurnSpeed = 200.0
      modelv2_send.modelV2.meta.laneChangeAvailableLeft = DH.lane_change_available_left
      modelv2_send.modelV2.meta.laneChangeAvailableRight = DH.lane_change_available_right
      if not vision_only and DH.lane_change_state == log.LaneChangeState.preLaneChange:
        modelv2_send.modelV2.meta.laneChangeTrafficBlocked = DH.waiting_for_side_traffic(
          sm.valid['radarState'] and 0 <= indicator_now - sm.recv_time['radarState'] < .35, indicator_valid)
      if not vision_only:
        modelv2_send.modelV2.meta.laneChangeHold, modelv2_send.modelV2.meta.laneChangeHoldSeconds = DH.hold_reason()
        modelv2_send.modelV2.meta.laneChangeHoldWidth, modelv2_send.modelV2.meta.laneChangeWaitLeft = DH.hold_numbers()
      modelv2_send.modelV2.meta.leftLaneMark, modelv2_send.modelV2.meta.rightLaneMark = DH.lane_marks.left.code, DH.lane_marks.right.code
      mt3 = time.perf_counter()
      drivingdata_send.drivingModelData.modelExecutionTime = mt3 - mt1

      fill_driving_model_data(drivingdata_send, modelv2_send)
      # Slow PC inference can exceed locationd's rewind window. The simulator
      # pose represents current simulated motion, so timestamp it at publish.
      pose_timestamp_eof = time.monotonic_ns() if SIMULATION else meta_main.timestamp_eof
      fill_pose_msg(posenet_send, model_output, meta_main.frame_id, vipc_dropped_frames, pose_timestamp_eof, live_calib_seen)
      pm.send('modelV2', modelv2_send)
      pm.send('drivingModelData', drivingdata_send)
      pm.send('cameraOdometry', posenet_send)
      if usbgpu_startup_pending:
        # Clear only after all first-frame outputs are on the bus so selfdrived
        # cannot observe "ready" before modelV2 and its dependants can run.
        params.put_bool("UsbGpuLoading", False)
        usbgpu_startup_pending = False
        cloudlog.warning("eGPU first model output published; startup complete")
        log_event('live_output_resumed', frame_id=meta_main.frame_id, active_model='eGPU')
    last_vipc_frame_id = meta_main.frame_id
    if egpu_reload is not None and getattr(model, 'idle', True) and egpu_reload.tick(sm):
      # The manager starts modeld again, which then loads the powered eGPU as at any ignition.
      params.put_bool("UsbGpuLoading", True)
      return
    if not internal_primary and _compiled and not model.usbgpu and getattr(model, 'idle', True):
      if voltage_recovery is None and frame % 100 == 0 and not params.get_bool("UsbGpuActive"):
        from openpilot.selfdrive.modeld.egpu_voltage_recovery import FaultRecovery, VoltageRecovery, car_limits, low_voltage_trip, recoverable_fault
        if low_voltage_trip():
          voltage_recovery = VoltageRecovery(limits=car_limits(CP))
        elif sunny_big and not lat2v_requested and egpu_recovery is None and egpu_reload is None and recoverable_fault(sunny_big) is not None:
          # A precompiled model has its own recovery beside the internal one.
          voltage_recovery = FaultRecovery(sunny_big)
      if voltage_recovery is not None and voltage_recovery.tick(sm):
        params.put_bool("UsbGpuStartupFailed", False)
        params.put_bool("UsbGpuLoading", True)
        return
    # An idle Jetlink wrapper still runs the internal model.
    if egpu_recovery is not None and (model is small_model or
                                      getattr(model, 'small', None) is small_model and getattr(model, 'idle', False)):
      try:
        # Observe actual publication and full post-camera work, not just a
        # successful GPU call. Recovery never supplies a substitute prediction.
        now = time.monotonic()
        healthy_output = (model_output is not None and modelv2_send.valid and
                          0 <= now - meta_main.timestamp_eof * 1e-9 < .15)
        egpu_recovery.observe(healthy_output, now - camera_ready, vipc_dropped_frames)
        recovered = egpu_recovery.tick(sm, params.get_bool('UsbGpuPresent'))
        if recovered is not None:
          if model is not small_model:
            model.close()
          model = recovered
          internal_needs_reset = True
          params.put_bool('UsbGpuStartupFailed', False)
          params.put_bool('UsbGpuActive', True)
          params.put_bool('UsbGpuLoading', True)
          usbgpu_startup_pending = True
          run_count = 0
          cloudlog.warning('eGPU recovered; selected at the Jetlink transition gate')
      except Exception:
        cloudlog.exception('eGPU recovery disabled; retaining internal model')
        if egpu_recovery.task is not None:
          egpu_recovery.task.cancel.set()
        egpu_recovery = None
    camera_gap.record(meta_main.frame_id, vipc_dropped_frames, inference_backend,
                      camera_wait=(camera_ready - loop_start) * 1000,
                      before_inference=(inference_started - camera_ready) * 1000,
                      inference=model_execution_time * 1000,
                      postprocess=(time.perf_counter() - mt2) * 1000,
                      loop=(time.monotonic() - loop_start) * 1000)
    diagnostics.record(
      context={'backend': inference_backend, 'usbgpu': inference_usbgpu, 'frame_id': meta_main.frame_id},
      camera_wait_ms=(camera_ready - loop_start) * 1000,
      camera_age_at_run_ms=camera_age_at_run_ms,
      inference_ms=model_execution_time * 1000, inference_thread_cpu_ms=inference_cpu_ms,
      postprocess_ms=(time.perf_counter() - mt2) * 1000,
      loop_ms=(time.monotonic() - loop_start) * 1000, thread_cpu_ms=(time.thread_time() - cpu_start) * 1000,
      dropped_frames=vipc_dropped_frames, published=int(model_output is not None),
    )


if __name__ == "__main__":
  try:
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true', help='A boolean for demo mode.')
    args = parser.parse_args()
    main(demo=args.demo)
  except KeyboardInterrupt:
    cloudlog.warning("got SIGINT")
