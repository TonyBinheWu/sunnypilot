"""C4 selection, parked validation and the modeld-side lat2v handoff."""
from contextlib import suppress
from functools import lru_cache
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

from openpilot.common import sunny_models
from openpilot.common.model_download import notify


def parking_mode(params):
  if not params.get_bool('IsOffroad') or params.get_bool('IsOnroad') or params.get_bool('IsEngaged'):
    return None
  flags = [params.get_bool(key) for key in ('ForceOffroad', 'ForceOffroadActive', 'ForceOffroadObserver')]
  if not any(flags):
    return 'offroad'
  return 'powered_park' if all(flags) else None


@lru_cache(maxsize=1)
def parking_monitor():
  from openpilot.cereal import messaging
  return messaging.SubMaster(['carState', 'pandaStates', 'deviceState'])


_parking_lock = threading.Lock()


def strictly_parked(params, mode=None, *, wait=False):
  from openpilot.common.forced_offroad import fresh, parked_reason
  current = parking_mode(params)
  if current is None or (mode is not None and current != mode):
    return False
  if current == 'offroad':
    return True
  # Vehicle-powered Chestnut can stay on in the existing read-only Park session.
  # A requested toggle or a carState retained from before that session is insufficient.
  try:
    from openpilot.cereal import messaging
  except ImportError:
    return False
  with _parking_lock:
    deadline = time.monotonic() + (2 if wait else 0)
    while True:
      try:
        sm = parking_monitor()
        sm.update(100 if wait else 0)
      except (OSError, messaging.IpcError):
        return False
      now = time.monotonic()
      if parking_mode(params) != current:
        return False
      if all(fresh(sm, service, age, now) for service, age in (('deviceState', 1.5), ('carState', .5), ('pandaStates', .5))):
        pandas = sm['pandaStates']
        return (not sm['deviceState'].started and not parked_reason(sm, now) and not sm['carState'].canTimeout and
                any(p.ignitionLine or p.ignitionCan for p in pandas) and
                all(str(p.pandaType) != 'unknown' and str(p.safetyModel) in ('silent', 'noOutput') and not p.controlsAllowed for p in pandas))
      if now >= deadline:
        return False


class WaitingForRecordings(ValueError):
  def __init__(self, detail, inventory):
    super().__init__(detail)
    self.inventory = inventory


# Asius documents up to 30 minutes for cold graph compilation. This parked watchdog is per step.
REPLAY_IDLE_TIMEOUT = 40 * 60


def guarded(command, offroad, progress, env=None, *, mode, idle_timeout=None):
  from openpilot.selfdrive.alpamayo.install import ROOT, STATUS
  # Bind the installer, package manager and verifier to this parking session.
  if not offroad():
    raise ValueError('Park before preparing lat2v')
  ROOT.mkdir(parents=True, exist_ok=True)
  with (ROOT/'preparation.log').open('ab') as log:
    # A host-interpreter supervisor can still read Params while an isolated GPU
    # process runs. If the initiating Web/native UI exits, its entire job stops.
    runner = [sys.executable, '-m', 'openpilot.selfdrive.alpamayo.carrot', str(os.getpid()), mode,
              json.dumps(command), json.dumps({k: v for k, v in (env or {}).items() if os.environ.get(k) != v})]
    child = subprocess.Popen(runner, start_new_session=True, stdout=log, stderr=log)
    last_progress = time.monotonic()
    last_step = None
    try:
      while child.poll() is None:
        if not offroad():
          raise ValueError('lat2v preparation interrupted by ignition')
        try:
          state = json.loads(STATUS.read_bytes())
          notify(progress, state.get('phase', 'installing'), state['text'], state.get('received', 0), state.get('total'))
          if idle_timeout is not None and state.get('step') == 'verify':
            step = (state['text'], state.get('stage'), state.get('completed'))
            if step != last_step:
              last_progress, last_step = time.monotonic(), step
        except (OSError, ValueError, KeyError):
          pass
        if idle_timeout is not None and time.monotonic()-last_progress >= idle_timeout:
          detail = last_step[0] if last_step else 'Starting parked replay'
          raise ValueError(f'No verification progress for {int(idle_timeout)} s: {detail}')
        time.sleep(.25)
      if child.returncode:
        try:
          state = json.loads(STATUS.read_bytes())
        except (OSError, ValueError):
          state = {}
        if child.returncode == 2 and state.get('step') == 'waiting_recordings':
          raise WaitingForRecordings(state['text'], state['inventory'])
        detail = state.get('text') if state.get('step') == 'error' else None
        raise ValueError(detail or 'lat2v preparation failed; see its preparation.log')
    finally:
      if child.poll() is None:
        with suppress(ProcessLookupError):
          os.killpg(child.pid, signal.SIGTERM)
        try:
          child.wait(timeout=3)
        except subprocess.TimeoutExpired:
          pass
        # A compiler or GPU worker may outlive its supervisor after SIGTERM.
        with suppress(ProcessLookupError):
          os.killpg(child.pid, signal.SIGKILL)
        child.wait()


def prepare_selection(offroad, progress=None):
  from openpilot.common.params import Params
  from openpilot.system.hardware import HARDWARE
  from openpilot.selfdrive.alpamayo import install

  if HARDWARE.get_device_type() != 'mici':
    raise ValueError('lat2v requires a comma four')
  params = Params()
  mode = parking_mode(params)
  def parked():
    return mode is not None and offroad() and strictly_parked(params, mode)
  if not parked():
    raise ValueError('Waiting for a confirmed parking session to prepare lat2v')
  if not install.ready():
    install.ROOT.mkdir(parents=True, exist_ok=True)
    (install.ROOT/'installed').unlink(missing_ok=True)
    install.status('prepare', 'Preparing pinned lat2v runtime and model')
    guarded([sys.executable, '-m', 'openpilot.selfdrive.alpamayo.install'], parked, progress, mode=mode)
  if not install.subtitles_ready():
    try:
      guarded([sys.executable, '-m', 'openpilot.selfdrive.alpamayo.install', '--subtitles'], parked, progress, mode=mode)
    except ValueError:
      if not parked():
        raise
      install.status('subtitles', 'Chinese subtitles unavailable; using original model text')


def replay_parked():
  """Optional recording diagnostic, independent of the next-boot selection."""
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo import install
  from openpilot.selfdrive.alpamayo.shadowd import worker_environment
  from openpilot.system.hardware.usbgpu import get_usbgpu_device, get_usbgpu_power_status
  from openpilot.system.hardware.hw import Paths
  params = Params()
  mode = parking_mode(params)
  def parked(*, wait=False):
    return mode is not None and strictly_parked(params, mode, wait=wait) and not sunny_models.lat2v_request()
  if not sunny_models.lat2v_supported() or not parked(wait=True) or not install.ready():
    raise ValueError('Park the C4 and finish installing lat2v before replay')
  bridge = get_usbgpu_device()
  if bridge is None or bridge.speed_mbps < 5000:
    raise ValueError('lat2v downloaded; connect a powered 5 Gbps Chestnut to verify')
  if not install.replay_passed():
    # USB bus power can keep the bridge visible when the GPU's switched 12 V is off.
    # Bridges without readable telemetry still use the existing PCIe/inference checks.
    try:
      supply = get_usbgpu_power_status()
    except (OSError, RuntimeError, ImportError, ValueError):
      supply = None
    if supply is not None and (problem := supply.supply_problem()):
      detail = f'Waiting for eGPU power: {problem}'
      install.status('waiting_egpu', detail, voltage_mv=supply.voltage_mv, current_ma=supply.current_ma, power_fault=supply.fault)
      raise ValueError(detail)
    config = json.loads(install.CONFIG.read_bytes())
    install.status('verify', 'Finding paired C4 recordings', phase='verifying', stage='scan')
    command = [config['python'], '-m', 'openpilot.selfdrive.alpamayo.qualify', Paths.log_root()]
    guarded(command, parked, None, worker_environment(config, Path(config['cache'])), mode=mode, idle_timeout=REPLAY_IDLE_TIMEOUT)
    if not parked():
      raise ValueError('Ignition changed before lat2v verification completed')
    key = sunny_models.key_for(True, True)
    if key in sunny_models.EDGE_MODELS:
      from openpilot.selfdrive.alpamayo import edge_c4
      report = json.loads((install.ROOT/'replay-result.json').read_bytes())
      if (report.get('projection_sha256') != edge_c4.TUNED or report.get('selection_id') != key
          or report.get('package_sha256') != edge_c4.digest(key)):
        raise ValueError('Replay did not evaluate the selected C4 projection')
    install.write(install.ROOT/'qualified', install.qualification_id()+'\n')


class CarrotPlan:
  def __init__(self, messaging, params):
    self.messaging = messaging
    self.params = params
    self.sock = None

  def set_connected(self, connected):
    from openpilot.selfdrive.alpamayo.planner import BigModelState, PlanSelector
    if connected == (self.sock is not None):
      return
    try:
      self.sock = self.messaging.sub_sock('alpamayoPlan') if connected else None
    except (OSError, self.messaging.IpcError):
      return  # The GPU worker can still be starting. Retry at the next bridge poll.
    self.selector = PlanSelector() if connected else None
    self.state = BigModelState(time.monotonic()) if connected else None
    self.params.put_bool('UsbGpuActive', False)
    self.params.put_bool('UsbGpuLoading', connected)
    self.params.put_bool('Lat2vWaitingDisengaged', False)
    self.params.put_bool('UsbGpuStartupFailed', False)
    sunny_models.mark_load(True, None)

  def update(self, sm, event, local_action, lat_delay, long_delay, v_ego_stopping, radar_guard=False):
    from openpilot.selfdrive.alpamayo.planner import BigModelState
    if self.sock is None:
      return
    now = time.monotonic_ns()
    try:
      messages = self.messaging.drain_sock(self.sock)
    except (OSError, self.messaging.IpcError):
      self.set_connected(False)
      return
    for msg in messages:
      if msg.valid:
        self.selector.receive(msg.alpamayoPlan, now, msg.logMonoTime)
    cs, pose = sm['carState'], sm['livePose']
    pose_fresh = (sm.all_checks(['livePose', 'carState']) and cs.canValid and pose.inputsOK and
                  pose.sensorsOK and pose.posenetOK and pose.orientationNED.valid and
                  0 <= now-pose.timestamp < 250_000_000 and 0 <= now-sm.logMonoTime['carState'] < 150_000_000)
    if pose_fresh and sm.updated['livePose']:
      self.selector.motion(pose.timestamp, cs.vEgo, -pose.orientationNED.z)
    m = event.modelV2
    m.localAction = local_action
    candidate = None
    if (event.valid and pose_fresh and sm.all_checks(['liveCalibration', 'carControl']) and
        str(sm['liveCalibration'].calStatus) == 'calibrated' and self.selector.pose_at(self.selector.query) is not None):
      candidate = self.selector.candidate_action(now, cs.vEgo, lat_delay, long_delay, v_ego_stopping)
    if candidate is not None and radar_guard:
      from openpilot.selfdrive.controls.lib.near_radar import MAX_SPEED, boot_time_ns, occupied_side
      curvature = candidate['desiredCurvature']
      if 0 < cs.vEgo <= MAX_SPEED and abs(curvature) > .01:
        side = 'right' if curvature > 0 else 'left'
        if occupied_side(sm, side, boot_time_ns()) is not False:
          candidate = None
    old = self.state.state
    control = sm['carControl']
    engaged = not sm.all_checks(['carControl']) or control.enabled or control.latActive or control.longActive
    if self.state.update(now*1e-9, candidate is not None, engaged):
      m.action = candidate
      m.alpamayoQueryMonoTime = self.selector.query
      m.alpamayoReasoning = self.selector.reasoning
    if self.state.state != old:
      active = self.state.state == BigModelState.ACTIVE
      failed = self.state.state == BigModelState.FAILED
      self.params.put_bool('UsbGpuActive', active)
      self.params.put_bool('UsbGpuLoading', False)
      self.params.put_bool('UsbGpuStartupFailed', failed)
      self.params.put_bool('Lat2vWaitingDisengaged', self.state.state == BigModelState.WAITING)
      sunny_models.mark_load(True, sunny_models.key_for(True, True) if failed else None)


def run_parked(parent, mode, command, environment):
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo.install import ROOT, status
  from openpilot.selfdrive.alpamayo.runtime import storage_ok
  params = Params()
  if os.getpgrp() != os.getpid() or os.getppid() != parent or not strictly_parked(params, mode, wait=True):
    return 1
  child = subprocess.Popen(command, env={**os.environ, **environment})
  while child.poll() is None:
    if not storage_ok(ROOT):
      status('error', 'Insufficient free space to preserve the recording reserve')
      os.killpg(os.getpid(), signal.SIGKILL)
    if os.getppid() != parent or not strictly_parked(params, mode):
      os.killpg(os.getpid(), signal.SIGKILL)
    time.sleep(.2)
  return child.returncode


if __name__ == '__main__':
  if sys.argv[1:] == ['--replay']:
    with sunny_models.choice_lock():
      replay_parked()
    sys.exit(0)
  sys.exit(run_parked(int(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3]), json.loads(sys.argv[4])))
