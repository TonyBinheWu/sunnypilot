"""sunnypilot plain artifact worker. Keep the selector's tinygrad out of the primary interpreter."""
import gc
import mmap
from multiprocessing.connection import Connection
import os
import sys
import threading
import time

from openpilot.common import sunny_models as library, openpilot10_models as op10


def watch_parent(pid):
  while os.getppid() == pid:
    time.sleep(.2)
  os._exit(1)


def load_lat2v3(model, extend, guard):
  """Verify all four raw outputs before frame fusion replaces the raw inputs."""
  from openpilot.sunnypilot.modeld_v2.helpers import PlainJit, read_parts
  parts, extras = read_parts(str(model))
  header, blob = parts['run']
  check = header.get('check')
  if not check or len(check['outputs']) != 4 or check.get('output_container') != 'output_buffers':
    raise ValueError('Missing lat2v-3 reference outputs')
  # Reuse the read-only weight allocations for the fused graph.
  shared = {}
  guard.check()
  from openpilot.selfdrive.modeld.egpu_events import log_event
  log_event('lat2v3_reference', ppt_w=guard.cap)
  PlainJit(header, blob, verify=True, shared=shared)
  guard.check()
  # _allocate_buffers gives writable scratch unique object keys. Only tuple keys
  # (immutable data and the device mapping flag) can be reused across graphs.
  shared = {key: value for key, value in shared.items() if isinstance(key, tuple)}
  log_event('lat2v3_reference_passed', ppt_w=guard.cap)
  fused, combined = extend(parts, extras)['run']
  return extras | {'run': PlainJit(fused, combined, shared=shared)}


def check_etcw_cadence(engine, frames, transforms, inputs, device, key):
  """Use the same 20 Hz startup budget as the other experimental ETCW variants."""
  durations = []
  for _ in range(20):
    start = time.monotonic()
    if (before_upload := engine.guard.before_upload) is not None:
      before_upload()
    result = engine.run(frames, transforms, inputs)
    if device.error_state.host.view(fmt='q')[0] or 'action' not in result or result['action'].shape != (1, 2):
      raise RuntimeError(f'{key} startup inference failed')
    durations.append(time.monotonic() - start)
  from openpilot.selfdrive.modeld.egpu_events import log_event
  log_event('etcw_cadence', model=key, frames=len(durations), mean_ms=round(sum(durations)*1000/len(durations), 2),
            max_ms=round(max(durations)*1000, 2))
  if sum(durations) > len(durations) * .05 or max(durations) >= .15:
    raise RuntimeError(f'{key} failed 20 Hz startup check')


def load_engine(key, w, h, validate_device=None, *, shared=None):
  if key in op10.MODELS:
    from openpilot.selfdrive.modeld.openpilot10 import load
    return load(key, w, h, validate_device, shared)
  entry = library.catalog()[key]
  model = library.model_file(key)
  big = entry['big']
  warp = library.warp_directory() / f"{'big_' if big else ''}driving_warp_{w}x{h}_tinygrad.pkl"
  # Host-sampled profiles do not load the separate stock GPU warp.
  if library.digest(model) != entry['sha256'] or ('camera_view' not in entry and library.digest(warp) != library.WARPS[warp.name][0]):
    raise ValueError('sunnypilot model or camera kernel checksum mismatch')
  supply = None
  if big:
    from openpilot.common import device_inference
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    claim_gpu_owner()
    if key == library.LAT2V_3 or (library.is_etcw(key) and (device_inference.C4 or device_inference.PHYSICAL)):
      from openpilot.selfdrive.modeld.egpu_power_guard import configure_etcw_load
      cap, supply = configure_etcw_load(lat2v3=key == library.LAT2V_3)
    else:
      from openpilot.selfdrive.modeld.egpu_power import configure_chestnut_power
      configure_chestnut_power()
  sys.path.insert(0, str(library.runtime()))
  os.environ.update(DEV='USB+AMD:LLVM' if big else 'QCOM', GMMU='0', JIT_BATCH_SIZE='0')
  from tinygrad import Device
  import tinygrad
  from pathlib import Path
  if not Path(tinygrad.__file__).resolve().is_relative_to(library.runtime().resolve()):
    raise RuntimeError('Incorrect tinygrad runtime')
  from openpilot.sunnypilot.modeld_v2.helpers import load_model, patch_fetch_fw
  patch_fetch_fw()
  from openpilot.sunnypilot.modeld_v2.frame_fusion import fused_with_warp
  from openpilot.sunnypilot.modeld_v2.model_adapters import get_model_adapter
  from openpilot.sunnypilot.modeld_v2.inference import Inference
  if big:
    usb = Device['AMD'].is_usb
    if (usb() if callable(usb) else usb) is not True:
      raise RuntimeError('USB AMD backend required')
  guard = None
  if supply is not None:
    from openpilot.selfdrive.modeld.egpu_power_guard import attach
    guard = attach(Device['AMD'], cap, expected_direct=supply)
    if supply is not None:
      from openpilot.selfdrive.modeld.egpu_power_guard import limit_etcw_boost
      limit_etcw_boost(Device['AMD'], guard, key)
  if validate_device is not None:
    validate_device(Device['AMD'])
  device = 'AMD' if big else 'QCOM'
  if 'camera_view' in entry:
    from openpilot.sunnypilot.modeld_v2.tw_runtime import create_engine
    engine = create_engine(model, entry, int(w), int(h), Device[device])
  else:
    extend = fused_with_warp(int(w), int(h), big)
    jits = load_lat2v3(model, extend, guard) if key == library.LAT2V_3 else load_model(str(model), extend=extend)
    adapter = get_model_adapter(jits, int(w), int(h), device, device, jits['metadata'].get('warp_dev',device), big)
    engine = Inference(adapter, entry)
  if guard is not None:
    guard.check()
    engine.guard = guard
  return engine


def watch_parked_test(key, args):
  if key != op10.SPRINGBOK or args != ['--parked-test']:
    raise ValueError('Invalid parked model request')
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo.carrot import strictly_parked
  params = Params()
  if not strictly_parked(params, 'powered_park', wait=True):
    raise RuntimeError('Powered Park observer required')

  def watch():
    try:
      while strictly_parked(params, 'powered_park'):
        time.sleep(.04)
    finally:
      os._exit(79)

  threading.Thread(target=watch, daemon=True).start()


def bind_camera_packet(adapter, shared, planes, tensor):
  """Share an unsplit NPY upload packet with modeld. No GPU mapping of cached VisionIPC buffers."""
  import numpy as np
  if adapter.chestnut is not True or adapter.frame_copy_size != planes:
    return None
  names = [adapter._road_key, adapter._wide_key]
  if list(adapter._vision_input_names) != names or 'light_img' in adapter.numpy_inputs:
    return None
  if adapter.is_native:
    if adapter.split or adapter.warp_frame_size != planes or adapter.frames.shape != (2, planes):
      return None
    old, slots = adapter.packed_input, adapter.frames
  else:
    if not hasattr(adapter, 'frame_slots') or 'packed_npy_inputs' not in adapter.input_queues or set(adapter.frame_slots) != set(names):
      return None
    slots = [adapter.frame_slots[name] for name in names]
    old = slots[0].base
  if not isinstance(old, np.ndarray) or old.dtype != np.uint8 or old.ndim != 1 or not old.flags.c_contiguous:
    return None
  head = old.nbytes - 2 * planes
  if not 0 <= head <= 65536 or old.nbytes > len(shared):
    return None
  for index, frame in enumerate(slots):
    if (frame.dtype != np.uint8 or not frame.flags.c_contiguous or frame.nbytes != planes or
        frame.ctypes.data != old.ctypes.data + head + index * planes):
      return None
  packet = np.frombuffer(shared, np.uint8, count=old.nbytes)
  views = {}
  for key, view in adapter.numpy_inputs.items():
    offset = view.ctypes.data - old.ctypes.data
    if offset < 0 or offset + view.nbytes > head or not view.flags.c_contiguous:
      return None
    views[key] = np.ndarray(view.shape, view.dtype, buffer=packet, offset=offset)
  host = tensor(packet, device='NPY').realize()
  mapped = np.frombuffer(host._buffer().as_memoryview(allow_zero_copy=True), np.uint8)
  if mapped.shape != packet.shape or mapped.ctypes.data != packet.ctypes.data:
    return None
  packet[:] = old
  pair = packet[head:].reshape(2, planes)
  if adapter.is_native:
    adapter.packed_input, adapter.host, adapter.frames = packet, host, pair
  else:
    adapter.input_queues['packed_npy_inputs'] = host
    adapter.frame_slots.update(zip(names, pair, strict=True))
  adapter.numpy_inputs.update(views)
  return head


class FrameGC:
  """Keep automatic cyclic collections out of USB snapshots and inference."""
  def __init__(self):
    # This process owns exactly one engine until exit. Freeze the persistent
    # warmed graph, not the temporary buffers left by loading or self-test.
    gc.collect()
    gc.freeze()
    gc.disable()
    self.remaining = 100

  def after_send(self):
    self.remaining -= 1
    if self.remaining == 0:
      gc.collect()
      self.remaining = 100


def plane_span(engine, sampled, allocation):
  # Native split inputs slice warp_frame_size before staging to QCOM.
  # Legacy QCOM passes the entire Tensor to its warp and must stay full size.
  adapter = engine.adapter
  if sampled:
    span = engine.sampler.length
  elif getattr(adapter, 'is_native', False):
    span = adapter.warp_frame_size
  elif getattr(adapter, 'chestnut', False):
    span = adapter.frame_copy_size
  else:
    return None
  stride, rows, uv, size = adapter.nv12_info
  return span if allocation == size and span == stride * (rows + uv) and 0 < span < size else None


def wait_for_springbok_input(conn, guard):
  """Refresh SMU and PPT while modeld prepares the internal standby.

  This is a single-owner wait. Never consume a request or authorize an
  upload here. If input wins the race the graph still checks its own guard.
  """
  while True:
    remaining = guard.check_at - time.monotonic() - .080
    if conn.poll(max(0., remaining)):
      return
    guard.check_at = None
    guard.check()


def main():
  key, w, h, socket_fd, file_fd, parent, *args = sys.argv[1:]
  threading.Thread(target=watch_parent, args=(int(parent),), daemon=True).start()
  conn = Connection(int(socket_fd))
  try:
    import numpy as np
    shared = mmap.mmap(int(file_fd), 0)
    result_fd = None
    if args[:1] == ['--output-slot']:
      result_fd, args = int(args[1]), args[2:]
    if args:
      watch_parked_test(key, args)
    if key in op10.MODELS:
      engine = load_engine(key, int(w), int(h), shared=shared)
      if args:
        print('Springbok', engine.guard.link_mbps, engine.guard.last, flush=True)
    else:
      engine = load_engine(key, int(w), int(h))
    from tinygrad import Device
    from openpilot.selfdrive.modeld.gpu_workload import GpuWorkload
    workload = GpuWorkload(Device["AMD"], key) if engine.chestnut else None
    if workload is not None:
      workload.guard = getattr(engine, 'guard', None)
    adapter = engine.adapter
    if 'fidx' in adapter.numpy_inputs:
      from openpilot.common.params import Params
      engine.fidx = library.model_fidx(Params())
    offset = op10.HOST_HEADER if key in op10.MODELS else 0
    size = (len(shared) - offset) // 2
    frames = {name: np.frombuffer(shared, np.uint8, size, offset + i * size)
              for i, name in enumerate((adapter._road_key, adapter._wide_key))}
    # Exercise the selected model's actual output contract before declaring it loadable.
    dummy = {'desire_pulse': np.zeros(8), 'lateral_control_params': np.zeros(2),
             'action_t': np.zeros(2), 'traffic_convention': np.array([1., 0.])}
    sampled = 'camera_view' in library.catalog().get(key, {})
    direct = None
    if not sampled and key not in op10.MODELS and getattr(adapter, 'chestnut', False) is True:
      from tinygrad import Tensor
      from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
      stride, rows, uv_rows, allocation = get_nv12_info(int(w), int(h))
      if size != allocation:
        raise ValueError('Unexpected camera allocation')
      direct = bind_camera_packet(adapter, shared, stride * (rows + uv_rows), Tensor)
      from openpilot.selfdrive.modeld.egpu_events import log_event
      log_event('sunny_camera_packet', model=key, direct=direct is not None,
                ipc_bytes=2 * (stride * (rows + uv_rows) if direct is not None else size))
      if direct is not None:
        frames = {}  # The parent writes both camera planes in place before sending each command.
    span = plane_span(engine, sampled, size) if direct is None and key not in op10.MODELS else None
    if span is not None:
      frames = {name: frame[:span] for name, frame in frames.items()}
    if sampled:
      from openpilot.sunnypilot.modeld_v2.tw_runtime import startup_transforms
      transforms = startup_transforms((int(w), int(h)))
    else:
      transforms = {name: np.eye(3, dtype=np.float32) for name in ('img', 'big_img')}
    # Exercise consecutive queue submissions and AMD readback before handing
    # the worker to modeld. A single successful warp does not cover frame two.
    for _ in range(3 if engine.chestnut else 1):
      warm_output = engine.run(frames, transforms, dummy)
      if engine.chestnut and Device['AMD'].error_state.host.view(fmt='q')[0]:
        raise RuntimeError('AMD runtime error during sunnypilot warmup')
    if key == library.LAT2V_3 or (key in (library.ETCW, library.ETCW_CHOICE) and engine.guard is not None):
      check_etcw_cadence(engine, frames, transforms, dummy, Device['AMD'], key)
    if sampled:
      engine.check_cadence(frames, Device['AMD'] if engine.chestnut else None)
    engine.reset()
    views = [k for k in ('nav_map', 'navigation') if k in adapter.numpy_inputs]
    if direct is not None:
      ready = {'views': views, 'packet_offset': direct}
    elif span is not None:
      ready = {'views': views, 'plane_bytes': span}
    else:
      ready = views
    slot = None
    if result_fd is not None:
      from openpilot.selfdrive.modeld.egpu_output_slot import VERSION, OutputSlot, describe
      if engine.chestnut and (spec := describe(warm_output)):
        slot = OutputSlot(result_fd, spec, writer=True)
        ready = (VERSION, ready, spec)
      os.close(result_fd)
    del warm_output
    frame_gc = FrameGC()
    # A competing parent watcher must not hold the GIL for the entire
    # 5 ms voltage budget. The native supervisor remains independent.
    sys.setswitchinterval(min(sys.getswitchinterval(), .001))
    conn.send((True, ready))
    if key == op10.SPRINGBOK:
      wait_for_springbok_input(conn, engine.guard)
    next_report = 0.
    while True:
      cmd = conn.recv()
      if isinstance(cmd, str) and cmd == 'reset':
        engine.reset()
        conn.send((True, None))
      else:
        started = time.monotonic()
        # Springbok checks on the actual NV12 upload, including warmup.
        if key != op10.SPRINGBOK and (before_upload := getattr(getattr(engine, 'guard', None), 'before_upload', None)) is not None:
          before_upload()
        output = engine.run(frames, *cmd)
        if engine.chestnut and Device['AMD'].error_state.host.view(fmt='q')[0]:
          raise RuntimeError('AMD runtime error')
        conn.send((True, slot.send(output) if slot is not None else output))
        if key == op10.SPRINGBOK or (library.is_etcw(key) and engine.guard is not None):
          # Refresh SMU/PPT a frame early in the idle interval. Synchronous
          # checks before and after each graph remain mandatory if overdue.
          if time.monotonic() + .080 >= engine.guard.check_at:
            engine.guard.check_at = None
            engine.guard.check()
        if workload:
          finished = time.monotonic()
          workload.completed(started, finished)
          if hasattr(engine, 'sample_ms') and finished >= next_report and finished-started >= .05:
            from openpilot.selfdrive.modeld.egpu_events import log_event
            next_report = finished + 5.
            log_event('sunny_sampled_slow', model=key, sampling_ms=round(engine.sample_ms, 2),
                      worker_ms=round((finished-started)*1000, 2))
        del output, cmd
        frame_gc.after_send()
  except (EOFError, BrokenPipeError):
    pass
  except Exception as exc:
    conn.send((False, str(exc) or type(exc).__name__))
  finally:
    conn.close()
    if key == op10.SPRINGBOK or library.is_etcw(key):
      # Stop native sampling together with the owner, before Python destructors
      # can tear down the shared libusb handle.
      os._exit(0)


if __name__ == '__main__':
  main()
