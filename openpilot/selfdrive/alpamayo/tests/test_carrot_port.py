from types import SimpleNamespace
import os
import subprocess
import sys

import numpy as np
import pytest

from openpilot.cereal import car, log
from openpilot.common import sunny_models
from openpilot.selfdrive.alpamayo import install
from openpilot.selfdrive.alpamayo.capture import state_value
from openpilot.selfdrive.alpamayo.carrot import strictly_parked
from openpilot.selfdrive.alpamayo.inference import chestnut_vram
from openpilot.selfdrive.alpamayo.planner import MAX_LATENCY, PlanSelector
from openpilot.selfdrive.alpamayo.selected.frozen import manifest, verify_assets
from openpilot.selfdrive.controls.lib.near_radar import ClosingLead, occupied_side


@pytest.mark.parametrize('scenario,expected', [
  ('success', None), ('child_exit', 'Inference worker exited'), ('brief_jitter', None),
  ('sustained_jitter', 'wideRoadCameraState frequency out of range'), ('hot', 'thermalStatus=red'),
  ('live_jitter', 'wideRoadCameraState frequency out of range'), ('monitor_stall', 'health monitor missing or stale'),
  ('stale_model', 'modelV2 invalid or stale'), ('low_ram', 'system_ram reserve'),
])
def test_supervisor_health_during_warmup_and_live_capture(tmp_path, monkeypatch, scenario, expected):
  from openpilot.selfdrive.alpamayo import capture, runtime, shadowd
  from openpilot.selfdrive.alpamayo.frontend import Store
  streams = SimpleNamespace(VISION_STREAM_WIDE_ROAD=object(), VISION_STREAM_ROAD=object())
  monkeypatch.setitem(sys.modules, 'msgq.visionipc', SimpleNamespace(VisionStreamType=streams))
  producer = capture.NativeProducer(Store())
  started = []
  monkeypatch.setattr(producer, '_start_thread', lambda fn, *args: started.append((fn.__name__, args)))
  monkeypatch.setattr(capture, 'NativeProducer', lambda store: producer)
  monkeypatch.setattr(shadowd, 'planner_mode', lambda: False)
  monkeypatch.setattr(runtime, 'resource_shortage', lambda *_: runtime.ResourceShortage('system_ram', 511, 768)
                      if tick and scenario == 'low_ram' else None)
  child = SimpleNamespace(returncode=None)
  child.poll = lambda: child.returncode
  monkeypatch.setattr(shadowd.subprocess, 'Popen', lambda *args, **kwargs: child)
  stopped = []
  monkeypatch.setattr(shadowd, 'stop_worker', stopped.append)
  tick, now = 0, 10_000_000_000
  monkeypatch.setattr(shadowd, 'time', SimpleNamespace(monotonic_ns=lambda: now, monotonic=lambda: now/1e9))
  def health():
    producer.health = dict(device_issue=None, cadence_issue=None, model_alive=True, time_ns=now, model_ns=now)

  def advance(_):
    nonlocal tick, now
    tick += 1
    now += 500_000_000
    health()
    if tick == 1:
      assert started == [('monitor_health', ()), ('states', ())]
      if scenario == 'child_exit':
        child.returncode = 1
      elif scenario == 'monitor_stall':
        producer.health['time_ns'] -= 500_000_000
      elif scenario == 'stale_model':
        producer.health['model_ns'] -= 250_000_000
      elif scenario in ('success', 'live_jitter', 'brief_jitter', 'sustained_jitter'):
        (tmp_path/'ready.json').write_text('{}')
    if (tick == 1 and scenario in ('brief_jitter', 'hot') or scenario == 'sustained_jitter' or
        tick == 2 and scenario == 'live_jitter'):
      producer.health['cadence_issue'] = 'wideRoadCameraState frequency out of range'
    if tick == 2 and scenario == 'hot':
      producer.health['device_issue'] = 'deviceState thermalStatus=red'
    if tick == 2 and scenario == 'brief_jitter':
      assert all(name != 'camera' for name, _ in started)
    if tick == 5:
      raise KeyboardInterrupt

  monkeypatch.setattr(producer.stop, 'wait', advance)
  health()
  error = runtime.ResourceShortage if scenario == 'low_ram' else shadowd.WorkerStopped
  with pytest.raises(error if expected else KeyboardInterrupt, match=expected):
    shadowd.supervise({'period_ms': 0, 'tinygrad': str(tmp_path)}, 'config', 'python', tmp_path, tmp_path, tmp_path, 'boot')
  assert stopped == [child]
  cameras = [args for name, args in started if name == 'camera']
  expected_cameras = [(1, streams.VISION_STREAM_WIDE_ROAD), (6, streams.VISION_STREAM_ROAD)]
  assert cameras == (expected_cameras if scenario in ('success', 'brief_jitter', 'live_jitter') else [])


def test_warmup_preserves_car_params_before_subscribing_to_live_history(monkeypatch):
  from openpilot.cereal import messaging
  from openpilot.selfdrive.alpamayo import capture
  producer = capture.NativeProducer(None)
  subscriptions = []
  monkeypatch.setattr(messaging, 'sub_sock', lambda name: subscriptions.append(name) or name)
  monkeypatch.setattr(messaging, 'drain_sock_raw', lambda sock: [])
  def advance(_):
    if not producer.live_inputs.is_set():
      assert subscriptions == ['carParams']
      producer.live_inputs.set()
    else:
      producer.stop.set()
  monkeypatch.setattr(producer.stop, 'wait', advance)
  producer.states()
  assert sorted(subscriptions) == sorted([capture.SERVICES.get(k, k) for k in capture.STATE_LIMITS] + ['modelV2'])


def test_health_snapshot_identifies_the_blocking_service_and_condition():
  from openpilot.selfdrive.alpamayo.capture import CAMERA_STATES, DEVICE_SERVICES, health_snapshot
  class States(dict):
    pass
  sm = States(deviceState=SimpleNamespace(deviceType='mici', thermalStatus='green'),
              **{s: SimpleNamespace(sensor='os04c10') for s in CAMERA_STATES})
  sm.valid, sm.alive, sm.freq_ok = (dict.fromkeys((*DEVICE_SERVICES, 'modelV2'), True) for _ in range(3))
  sm.logMonoTime = {'modelV2': 100}
  sm.freq_ok['roadCameraState'] = False
  assert health_snapshot(sm, 105) == dict(time_ns=105, device_issue=None, cadence_issue='roadCameraState frequency out of range',
                                         model_alive=True, model_ns=100)
  for service in DEVICE_SERVICES:
    sm.valid[service] = False
    assert health_snapshot(sm, 105)['device_issue'] == service + ' invalid'
    sm.valid[service] = True
    sm.alive[service] = False
    assert health_snapshot(sm, 105)['device_issue'] == service + ' missing or stale'
    sm.alive[service] = True
  sm['deviceState'].deviceType = 'tici'
  assert 'deviceType=tici' in health_snapshot(sm, 105)['device_issue']
  sm['deviceState'].thermalStatus = 'danger'
  assert 'thermalStatus=danger' in health_snapshot(sm, 105)['device_issue']
  sm['deviceState'].deviceType, sm['deviceState'].thermalStatus = 'mici', 'yellow'
  sm['wideRoadCameraState'].sensor = 'ar0231'
  assert health_snapshot(sm, 105)['device_issue'] == 'wideRoadCameraState sensor=ar0231'


def test_debug_model_comparison_cannot_stop_live_capture(monkeypatch):
  from openpilot import cereal
  from openpilot.selfdrive.alpamayo.capture import SmallModelOutput
  monkeypatch.setattr(cereal, 'messaging', SimpleNamespace(log_from_bytes=lambda raw: event.as_reader()), raising=False)
  event = log.Event.new_message(valid=True)
  model = event.init('modelV2')
  model.frameId = 42
  model.rawPredictions = b'\xff' * 70000
  row = SmallModelOutput(event.to_bytes(), model)
  assert row.decode()['frameId'] == 42 and 'rawPredictions' not in row.decode()
  model.alpamayoReasoning = 'x' * 70000
  assert row.decode() is None


@pytest.fixture
def chestnut_device():
  # The USB aperture and the allocator reserve are separate from the reported capacity.
  am = SimpleNamespace(vram=SimpleNamespace(nbytes=256 << 20), reserved_vram_size=64 << 20)
  return SimpleNamespace(arch='gfx1200', renderer=SimpleNamespace(target='USB+AMD:LLVM:gfx1200'), iface=SimpleNamespace(dev_impl=am))


@pytest.mark.parametrize(('reported_mib', 'nominal_gib'), [(8112, 8), (8176, 8), (8192, 8), (16304, 16), (16384, 16)])
def test_chestnut_reports_both_firmware_vram_and_board_capacity(chestnut_device, reported_mib, nominal_gib):
  reported = reported_mib << 20
  chestnut_device.iface.dev_impl.vram_size = reported
  assert chestnut_vram(chestnut_device) == (reported, nominal_gib << 30)


@pytest.mark.parametrize('reported', [None, 0, -1, '8192', (8 << 30) - 1, 4 << 30, 6 << 30, 7936 << 20, 8193 << 20, 0xffffffff << 20])
def test_chestnut_rejects_unknown_or_unsupported_capacity_with_reading(chestnut_device, reported):
  if reported is not None:
    chestnut_device.iface.dev_impl.vram_size = reported
  with pytest.raises(ValueError) as error:
    chestnut_vram(chestnut_device)
  assert f'{reported!r} bytes' in str(error.value)


@pytest.mark.parametrize(('arch', 'target'), [('gfx1201', 'USB+AMD:LLVM:gfx1201'), ('gfx1200', 'AMD:LLVM:gfx1200')])
def test_chestnut_rejects_other_targets_even_with_enough_memory(chestnut_device, arch, target):
  chestnut_device.arch, chestnut_device.renderer.target = arch, target
  chestnut_device.iface.dev_impl.vram_size = 8 << 30
  with pytest.raises(ValueError, match='USB[+]AMD:LLVM:gfx1200'):
    chestnut_vram(chestnut_device)


@pytest.mark.parametrize('native_patches', [False, True])
def test_compiler_probe_uses_both_pinned_libraries_and_reports_loader_error(monkeypatch, tmp_path, native_patches):
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(install, 'status', lambda *args: None)
  monkeypatch.setenv('LD_LIBRARY_PATH', 'system-libraries')
  libraries = []
  monkeypatch.setattr(install, 'install_compiler_library', lambda name, *pins: libraries.append(name))
  config = {'python': 'isolated-python', 'tinygrad': 'pinned-tinygrad', 'cache': str(tmp_path/'cache'),
            'inference': {'native_fresh_patches': native_patches}}
  def probe(command, *, env, capture_output, text):
    assert libraries == [install.LLVM_FILE, 'libz3.so.4']
    assert command[:2] == [config['python'], '-c']
    assert ('fresh_patches import library' in command[2]) == native_patches
    assert env['LLVM_PATH'] == str(tmp_path/'runtime'/install.LLVM_FILE)
    assert env['LD_LIBRARY_PATH'].split(os.pathsep) == [str(tmp_path/'runtime'), 'system-libraries']
    assert env['PYTHONPATH'].split(os.pathsep)[0] == config['tinygrad']
    return subprocess.CompletedProcess(command, 1, stderr='Traceback\nOSError: libz3.so.4 missing\n')
  monkeypatch.setattr(install.subprocess, 'run', probe)
  with pytest.raises(RuntimeError, match='runtime load failed: OSError: libz3.so.4 missing'):
    install.install_compiler(config)
  assert os.environ['LD_LIBRARY_PATH'] == 'system-libraries'


def test_shipped_camera_patch_library_matches_the_selected_recipe():
  from openpilot.selfdrive.alpamayo.selected.native_patches import OBJECT_NAME, OBJECT_SHA256
  assert install.file_sha256(install.HERE/'selected'/OBJECT_NAME) == OBJECT_SHA256


def test_parked_weight_preparation_rejects_bad_weights_without_opening_gpu(monkeypatch, tmp_path):
  config = {'python': 'isolated-python', 'tinygrad': 'pinned-tinygrad', 'cache': str(tmp_path/'cache'),
            'inference': {'fp8_cache': str(tmp_path/'fp8-cache')}}
  monkeypatch.setattr(install, 'status', lambda *args: None)
  monkeypatch.setenv('DEV', 'USB+AMD:LLVM')
  monkeypatch.setenv('ALLOW_DEVICE_USAGE', '1')

  def check(command, *, env, capture_output, text):
    assert command[:2] == [config['python'], '-c'] and command[-1] == config['inference']['fp8_cache']
    assert env['DEV'] == 'CPU' and env['ALLOW_DEVICE_USAGE'] == '0'
    assert env['PYTHONPATH'].split(os.pathsep)[0] == config['tinygrad']
    return subprocess.CompletedProcess(command, 1, stderr='ValueError: FP8 weight content differs')

  monkeypatch.setattr(install.subprocess, 'run', check)
  with pytest.raises(RuntimeError, match='FP8 weight content differs'):
    install.prepare_weight_proofs(config)
  assert os.environ['DEV'] == 'USB+AMD:LLVM' and os.environ['ALLOW_DEVICE_USAGE'] == '1'


@pytest.mark.parametrize('command', [['-c', 'import tinygrad'], ['-m', 'tinygrad']])
def test_worker_imports_pinned_tinygrad_from_any_launch_directory(tmp_path, command):
  from openpilot.selfdrive.alpamayo.shadowd import worker_environment
  checkout, pinned = tmp_path/'checkout', tmp_path/'pinned'
  for path in (checkout, pinned):
    path.mkdir()
    (path/'tinygrad.py').write_text(f'print({path.name!r})')
  env = worker_environment({'tinygrad': str(pinned)}, tmp_path)
  result = subprocess.run([sys.executable, *command], env=env, cwd=checkout, capture_output=True, text=True, check=True)
  assert result.stdout.strip() == 'pinned'


@pytest.mark.parametrize('legacy', ['failed', 'waiting_egpu', 'waiting_recordings'])
@pytest.mark.parametrize('installed', [False, True])
def test_legacy_replay_requests_resume_as_install_or_select_next_boot(monkeypatch, tmp_path, legacy, installed):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: False)
  request = sunny_models.queue_lat2v()
  sunny_models.update_lat2v_request(request['id'], legacy, 'Older parked replay')
  monkeypatch.setattr(install, 'ready', lambda: installed)
  sunny_models.freeze_boot()
  if installed:
    assert not sunny_models.lat2v_request() and sunny_models.key_for(True, boot=True) == sunny_models.LAT2V
  else:
    assert sunny_models.lat2v_request() == {'id': request['id'], 'state': 'queued'}
    assert sunny_models.key_for(True, boot=True) == sunny_models.LAT2V


def test_runtime_resumes_after_ignition_interrupts_dependency_install(monkeypatch, tmp_path):
  upstream = tmp_path/'upstream'
  subprocess.run(['git', 'init', '-q', str(upstream)], check=True)
  subprocess.run(['git', '-C', str(upstream), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                  'commit', '--allow-empty', '-qm', 'pinned test revision'], check=True)
  rev = subprocess.check_output(['git', '-C', str(upstream), 'rev-parse', 'HEAD'], text=True).strip()
  monkeypatch.setattr(install, 'SOURCES', [('nvidia', str(upstream), rev), ('tinygrad', str(upstream), rev)])
  monkeypatch.setattr(install, 'uv_environment', dict)
  monkeypatch.setattr(install, 'status', lambda *args: None)
  root = tmp_path/'runtime'
  attempts = []

  def deps(project, env):
    cache = root/'uv-cache'/'verified-wheel'
    attempts.append(project)
    if len(attempts) == 1:
      cache.parent.mkdir()
      cache.write_bytes(b'cached')
      upstream.rename(tmp_path/'offline')
      raise OSError('ignition interruption')
    assert cache.read_bytes() == b'cached'
    assert subprocess.check_output(['git', '-C', str(project), 'rev-parse', 'HEAD'], text=True).strip() == rev

  monkeypatch.setattr(install, 'install_dependencies', deps)
  with pytest.raises(OSError):
    install.install_runtime(root)
  assert not (root/'installed').exists()
  install.install_runtime(root)
  install.install_runtime(root)
  assert attempts == [root/'nvidia'] * 2


class Subscribers(dict):
  def all_checks(self, keys):
    return self.valid


def observations():
  sm = Subscribers(carState=car.CarState.new_message(canValid=True, vEgo=3., gearShifter='drive'),
                   radarState=log.RadarState.new_message())
  sm.valid = True
  sm.logMonoTime = {}
  sm['radarState'].leadOne = dict(status=True, radar=True, radarTrackId=4, dRel=2.5, yRel=.1, vRel=-2.)
  return sm


def advance(sm, stamp):
  sm.logMonoTime.update(carState=stamp, radarState=stamp)
  sm['radarState'].liveTracksMonoTime = sm['radarState'].cornerScanMonoTime = stamp
  sm['radarState'].carStateMonoTime = sm['radarState'].mdMonoTime = stamp
  return stamp


def confirmed(sm):
  guard = ClosingLead()
  for i in range(3):
    now = advance(sm, 1_000_000_000+50_000_000*i)
    assert guard.update(sm, now) == (i == 2)
  return guard, now


@pytest.mark.parametrize('reason', ['timestamp', 'future', 'can', 'fault', 'temporary', 'gear', 'speed', 'vision', 'identity', 'opening', 'far', 'nan', 'service'])
def test_front_radar_veto_releases(reason):
  sm = observations()
  guard, now = confirmed(sm)
  r, cs = sm['radarState'], sm['carState']
  now = advance(sm, now+50_000_000)
  if reason == 'timestamp': r.mdMonoTime -= 200_000_001
  elif reason == 'future': r.carStateMonoTime += 1
  elif reason == 'can': cs.canValid = False
  elif reason == 'fault': r.radarErrors.radarFault = True
  elif reason == 'temporary': r.radarErrors.radarUnavailableTemporary = True
  elif reason == 'gear': cs.gearShifter = 'reverse'
  elif reason == 'speed': cs.vEgo = 5.
  elif reason == 'vision': r.leadOne.radar = False
  elif reason == 'identity': r.leadOne.radarTrackId += 1
  elif reason == 'opening': r.leadOne.vRel = 1.
  elif reason == 'far': r.leadOne.dRel = 12.
  elif reason == 'nan': r.leadOne.yRel = float('nan')
  elif reason == 'service': sm.valid = False
  assert not guard.update(sm, now)


def test_duplicate_radar_samples_never_qualify():
  sm = observations()
  guard = ClosingLead()
  now = advance(sm, 1_000_000_000)
  assert not any(guard.update(sm, now+i) for i in range(10))
  for i in range(1, 5):
    # New model/fusion results can all use one held physical track message.
    stamp = advance(sm, now+i*25_000_000)
    sm['radarState'].liveTracksMonoTime = now
    assert not guard.update(sm, stamp)


@pytest.mark.parametrize('side', ['left', 'right'])
def test_side_range_validity_and_oem_lamp(side):
  sm = observations()
  now = advance(sm, 3_000_000_000)
  field = 'leads'+side.title()
  other = 'left' if side == 'right' else 'right'
  lead = sm['radarState'].leadOne.to_dict()
  setattr(sm['radarState'], field, [dict(lead, radar=False)])
  assert occupied_side(sm, side, now) is False
  setattr(sm['radarState'], field, [lead])
  assert occupied_side(sm, side, now) is True
  assert occupied_side(sm, other, now) is False
  setattr(sm['radarState'], field, [])
  sm['radarState'].cornerScanMonoTime = 0
  assert occupied_side(sm, side, now) is None
  setattr(sm['carState'], side+'Blindspot', True)
  assert occupied_side(sm, side, now) is True
  assert occupied_side(sm, side, now+300_000_000) is None


def test_packet_handoff_and_local_action_schema():
  q = 2_000_000_000
  msg = log.Event.new_message()
  plan = msg.init('alpamayoPlan')
  plan.queryMonoTime, plan.readyMonoTime = q, q+200_000_000
  plan.x, plan.y, plan.yaw = np.arange(1, 65, dtype=float).tolist(), [0.]*64, [0.]*64
  selector = PlanSelector()
  selector.receive(plan, q+max(MAX_LATENCY, 900_000_000), q+200_000_000)
  assert selector.path is None
  selector.receive(plan, q+210_000_000, q+200_000_000)
  assert selector.query == q
  model = log.Event.new_message().init('modelV2')
  model.localAction = log.ModelDataV2.Action.new_message(desiredCurvature=.01)
  model.action = dict(desiredCurvature=-.01, desiredAcceleration=-.1, desiredVelocity=2., shouldStop=False)
  assert model.action.desiredCurvature < 0 < model.localAction.desiredCurvature


def test_catalog_and_pinned_assets():
  assert (True, 'lat2v', 'lat2v (Nvidia)') in sunny_models.model_items()
  assert not any(not big and key == 'lat2v' for big, key, _ in sunny_models.model_items())
  assert len(install.identity()) == 64
  verify_assets()
  assert len(manifest()['objects']) == 48


@pytest.mark.parametrize('on', ['IsOnroad', 'IsEngaged', 'ForceOffroad', 'ForceOffroadActive', 'ForceOffroadObserver', None])
def test_parked_gate(on):
  flags = {'IsOffroad', on}
  assert strictly_parked(SimpleNamespace(get_bool=flags.__contains__)) is (on is None)
  flags.discard('IsOffroad')
  assert not strictly_parked(SimpleNamespace(get_bool=flags.__contains__))


def test_carrot_capture_wire_names():
  cs = car.CarState.new_message(canValid=True, vEgo=4.)
  assert state_value('carState', cs)[0]['vEgo'] == 4.
  cs.canValid = False
  assert not state_value('carState', cs)[1]


def test_parked_install_selects_without_gpu_or_recordings_and_keeps_current_boot(monkeypatch, tmp_path):
  import hashlib
  from openpilot.common import params as params_module
  from openpilot.selfdrive.alpamayo import carrot
  from openpilot.selfdrive.modeld import lat2v_installer as worker
  from openpilot.system.hardware import HARDWARE, usbgpu
  from openpilot.common.sunny_models import lat2v_install_requested

  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  flags = {'IsOffroad'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  monkeypatch.setattr(params_module, 'Params', lambda: params)
  monkeypatch.setattr(HARDWARE, 'get_device_type', lambda: 'mici')
  config = tmp_path/'lat2v'/'config.json'
  monkeypatch.setattr(install, 'ROOT', config.parent)
  monkeypatch.setattr(install, 'CONFIG', config)
  monkeypatch.setattr(install, 'STATUS', config.parent/'status.json')
  monkeypatch.setattr(install, 'qualification_id', lambda: 'this-c4')
  monkeypatch.setattr(install, 'graph_cache_present', lambda *args: install.complete())
  monkeypatch.setattr(install, 'subtitles_ready', lambda: True)
  monkeypatch.setattr(usbgpu, 'get_usbgpu_device', lambda: pytest.fail('offline installation accessed the USB bridge'))
  stages = []
  def run_stage(command, parked, *args, mode):
    assert parked() and mode == 'offroad'
    assert command[2] == 'openpilot.selfdrive.alpamayo.install'
    stages.append(command)
    if len(stages) == 1:
      raise ValueError('Network interrupted')
    config.write_text('{"python":"test-python","cache":"test-cache"}')
    (config.parent/'installed').write_text(hashlib.sha256(config.read_bytes()+install.identity().encode()).hexdigest())

  monkeypatch.setattr(carrot, 'guarded', run_stage)
  sunny_models.freeze_boot()
  assert not lat2v_install_requested(False, params, None)
  request = sunny_models.choose_model(True, 'lat2v', lambda: True, params=params)
  assert lat2v_install_requested(False, params, None) and not lat2v_install_requested(True, params, None)
  assert worker.prepare_once(params, request) == 60
  assert sunny_models.lat2v_install_status(None)['state'] == 'retry_download'
  assert sunny_models.lat2v_install_status('offroad') == {
    'state': 'waiting_offroad', 'previous_state': 'retry_download', 'detail': 'Network interrupted'}
  flags.add('ForceOffroad')
  assert not lat2v_install_requested(False, params, None)
  assert worker.prepare_once(params, sunny_models.lat2v_request()) is None and len(stages) == 1
  flags.remove('ForceOffroad')
  assert worker.prepare_once(params, sunny_models.lat2v_request()) is None and len(stages) == 2
  assert install.ready() and not install.replay_passed()
  assert not sunny_models.lat2v_request() and sunny_models.key_for(True) == 'lat2v'
  assert sunny_models.key_for(True, True) is None
  monkeypatch.setattr(sunny_models.library, 'boot_id', lambda: 'next-boot')
  sunny_models.freeze_boot()
  assert sunny_models.key_for(True, True) == 'lat2v'
  from openpilot.selfdrive.alpamayo.shadowd import planner_mode
  assert planner_mode() and not install.replay_passed()
  sunny_models.set_primary('internal', lambda: True)
  assert planner_mode()  # The choice is frozen for the boot.
  monkeypatch.setattr(sunny_models.library, 'boot_id', lambda: 'internal-boot')
  sunny_models.freeze_boot()
  assert not planner_mode()


def test_only_explicit_parked_replay_can_write_replay_proof(monkeypatch, tmp_path):
  import json
  from openpilot.common import params as params_module
  from openpilot.selfdrive.alpamayo import carrot, shadowd
  from openpilot.system.hardware import usbgpu
  params = SimpleNamespace(get_bool={'IsOffroad'}.__contains__)
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path/'models'))
  monkeypatch.setattr(params_module, 'Params', lambda: params)
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(install, 'CONFIG', tmp_path/'config.json')
  monkeypatch.setattr(install, 'STATUS', tmp_path/'status.json')
  monkeypatch.setattr(install, 'ready', lambda: True)
  monkeypatch.setattr(install, 'complete', lambda: True)
  monkeypatch.setattr(install, 'qualification_id', lambda: 'this-package')
  monkeypatch.setattr(shadowd, 'worker_environment', lambda *args: {})
  install.CONFIG.write_text('{"python":"worker","cache":"cache"}')
  bridge = None
  monkeypatch.setattr(usbgpu, 'get_usbgpu_device', lambda: bridge)
  with pytest.raises(ValueError, match='5 Gbps'):
    carrot.replay_parked()
  assert not install.replay_passed()
  bridge = SimpleNamespace(speed_mbps=5000)
  monkeypatch.setattr(usbgpu, 'get_usbgpu_power_status', lambda: usbgpu.UsbGpuPowerStatus(685, 1, False))
  with pytest.raises(ValueError, match='Waiting for eGPU power: 12V off'):
    carrot.replay_parked()
  state = json.loads(install.STATUS.read_bytes())
  assert (state['step'], state['voltage_mv'], state['power_fault']) == ('waiting_egpu', 685, False)
  assert not install.replay_passed()
  monkeypatch.setattr(usbgpu, 'get_usbgpu_power_status', lambda: usbgpu.UsbGpuPowerStatus(12100, 850, False))
  passes = False
  def guarded(command, parked, *args, mode, idle_timeout):
    assert command[:3] == ['worker', '-m', 'openpilot.selfdrive.alpamayo.qualify']
    assert mode == 'offroad' and parked() and idle_timeout > 0
    if not passes:
      raise ValueError('recordings unavailable')
  monkeypatch.setattr(carrot, 'guarded', guarded)
  with pytest.raises(ValueError, match='recordings unavailable'):
    carrot.replay_parked()
  assert not install.replay_passed()
  passes = True
  def unavailable():
    raise OSError('No power telemetry')
  monkeypatch.setattr(usbgpu, 'get_usbgpu_power_status', unavailable)
  carrot.replay_parked()
  assert install.replay_passed() and not sunny_models.key_for(True)


def test_prepare_only_a_previously_selected_lat2v_on_new_boot(monkeypatch, tmp_path):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: False)
  sunny_models.save('big', 'lat2v')
  sunny_models.freeze_boot()
  first = sunny_models.lat2v_request()
  assert first['state'] == 'queued' and 'lat2v_install' not in sunny_models.prefs(True)
  assert sunny_models.prefs()['big'] == sunny_models.key_for(True, boot=True) == 'lat2v'
  sunny_models.freeze_boot()
  assert sunny_models.lat2v_request() == first
  sunny_models.cancel_lat2v_request()
  monkeypatch.setattr(sunny_models.library, 'boot_id', lambda: 'qualified-boot')
  monkeypatch.setattr(install, 'ready', lambda: True)
  sunny_models.freeze_boot()
  assert not sunny_models.lat2v_request()


@pytest.mark.parametrize('installed', [False, True])
def test_select_lat2v_requests_external_role_for_next_boot(monkeypatch, tmp_path, installed):
  from openpilot.system.hardware import usbgpu
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: installed)
  monkeypatch.setattr(usbgpu, 'get_usbgpu_device', lambda: SimpleNamespace(speed_mbps=5000))
  sunny_models.save('primary', 'internal')
  params = SimpleNamespace(get_bool=lambda key: key == 'IsOffroad')
  request = sunny_models.choose_model(True, 'lat2v', lambda: True, params=params)
  assert not sunny_models.internal_primary()
  if not installed:
    assert sunny_models.queue_lat2v()['id'] == request['id']
    installed = True
  sunny_models.freeze_boot()
  cp = SimpleNamespace(notCar=False)
  assert not sunny_models.lat2v_enabled(False, params, cp)
  assert not sunny_models.lat2v_enabled(True, params, cp)  # 100 W release exceeds the accessory ceiling
  assert not sunny_models.lat2v_enabled(False, params, cp)
  monkeypatch.setattr(install, 'accessory_ready', install.ready)  # isolate selection with a compatible test profile
  assert sunny_models.lat2v_enabled(True, params, cp)
  assert not sunny_models.lat2v_enabled(False, params, cp)


def test_etcw_only_after_lat2v_failure_and_retry_next_drive(monkeypatch, tmp_path):
  sunny = sunny_models
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: True)
  monkeypatch.setattr(sunny, 'etcw_cached', lambda: cached)
  sunny.queue_lat2v()
  sunny.freeze_boot()
  cached = True
  sunny.choose_drive_fallback()
  assert sunny.key_for(True, True) == sunny.LAT2V
  sunny.mark_load(True, sunny.LAT2V)
  cached = False
  sunny.choose_drive_fallback()
  assert sunny.key_for(True, True) == sunny.LAT2V
  cached = True
  sunny.choose_drive_fallback()
  assert sunny.key_for(True) == sunny.LAT2V and sunny.key_for(True, True) == sunny.ETCW
  sunny.choose_drive_fallback()
  assert sunny.key_for(True, True) == sunny.LAT2V
  sunny.mark_load(True, sunny.LAT2V)
  sunny.mark_load(True, None)  # lat2v recovered before the next ignition.
  sunny.choose_drive_fallback()
  assert sunny.key_for(True, True) == sunny.LAT2V


def test_parked_install_activates_on_next_ignition_without_another_reboot(monkeypatch, tmp_path):
  from openpilot.system.hardware import usbgpu
  from openpilot.common.sunny_models import lat2v_enabled
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(usbgpu, 'get_usbgpu_device', lambda: bridge)
  monkeypatch.setattr(install, 'accessory_ready', install.ready)  # exercise installation independently of power eligibility
  # The package identity matches, but the graph cache still needs repair.
  graphs = False
  bridge = SimpleNamespace(speed_mbps=5000)
  monkeypatch.setattr(install, 'complete', lambda: True)
  monkeypatch.setattr(install, 'graph_cache_present', lambda *_: graphs)
  cp = SimpleNamespace(notCar=False)
  previous = next(key for key, row in sunny_models.catalog().items() if row['big'])
  sunny_models.save('big', previous)
  request = sunny_models.queue_lat2v()
  sunny_models.freeze_boot()
  assert sunny_models.prefs()['big'] == previous
  assert sunny_models.key_for(True, boot=True) == 'lat2v'
  assert not lat2v_enabled(False, None, cp)
  assert not lat2v_enabled(True, None, cp)
  assert not lat2v_enabled(False, None, cp)
  graphs = True
  assert sunny_models.update_lat2v_request(request['id'], 'saved', verified=install.ready)
  bridge = None
  assert not lat2v_enabled(True, None, cp)
  bridge = SimpleNamespace(speed_mbps=5000)
  assert lat2v_enabled(True, None, cp)
  assert not lat2v_enabled(False, None, cp)


def test_interrupted_install_and_replaced_request_cannot_select_a_model(monkeypatch, tmp_path):
  from openpilot.selfdrive.alpamayo import carrot
  from openpilot.selfdrive.modeld import lat2v_installer as worker
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: False)
  flags = {'IsOffroad'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  def choose(key):
    return sunny_models.choose_model(True, key, lambda: True, params=params)
  second = choose('lat2v')
  monkeypatch.setattr(carrot, 'prepare_selection', lambda allowed: flags.add('IsOnroad'))
  assert worker.prepare_once(params, second) is None
  assert sunny_models.key_for(True) == 'lat2v' and sunny_models.lat2v_install_status('offroad')['state'] == 'waiting_offroad'
  flags.remove('IsOnroad')
  def replace(allowed):
    choose('flip-flop')
    assert not allowed()
    assert choose('lat2v')['id'] != second['id']
  monkeypatch.setattr(carrot, 'prepare_selection', replace)
  assert worker.prepare_once(params, sunny_models.lat2v_request()) is None
  assert not sunny_models.update_lat2v_request(second['id'], 'saved', verified=lambda: True)
  assert sunny_models.lat2v_request()['state'] == 'queued' and sunny_models.key_for(True, boot=True) is None
  assert sunny_models.library.preferences()['selected'] == 'flip-flop'


def test_qualified_config_is_device_and_content_bound(tmp_path, monkeypatch):
  import hashlib
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  config = tmp_path/'config.json'
  monkeypatch.setattr(install, 'CONFIG', config)
  config.write_text('{}')
  (tmp_path/'installed').write_text(hashlib.sha256(config.read_bytes()+install.identity().encode()).hexdigest())
  monkeypatch.setattr(install, 'qualification_id', lambda: 'device-a')
  monkeypatch.setattr(install, 'graph_cache_present', lambda *args: True)
  assert install.ready() and not install.replay_passed()
  (tmp_path/'qualified').write_text('device-b')
  assert not install.replay_passed()
  (tmp_path/'qualified').write_text('device-a')
  assert install.replay_passed()
  config.write_text('{"changed":true}')
  assert not install.ready() and not install.replay_passed()


def test_installed_choice_reused_and_interrupted_save_recovered(monkeypatch, tmp_path):
  from openpilot.selfdrive.modeld import lat2v_installer as worker
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny_models, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(sunny_models.library, 'boot_id', lambda: 'first')
  installed = False
  monkeypatch.setattr(install, 'ready', lambda: installed)
  params = SimpleNamespace(get_bool={'IsOffroad'}.__contains__)
  def choose(key):
    return sunny_models.choose_model(True, key, lambda: True, params=params)
  choose('flip-flop')
  sunny_models.set_primary('internal', lambda: True)
  sunny_models.freeze_boot()
  request = choose('lat2v')
  assert choose('lat2v') == request and sunny_models.key_for(True, boot=True) is None
  installed = True  # Installation finished just before the old installer process exited.
  assert worker.prepare_once(params, request) is None
  assert not sunny_models.lat2v_request() and sunny_models.prefs()['big'] == 'lat2v'
  choose('flip-flop')
  assert choose('lat2v') == {} and not sunny_models.lat2v_request()
  assert not sunny_models.internal_primary() and sunny_models.key_for(True, boot=True) is None
  assert sunny_models.internal_primary(True)
  choose('flip-flop')
  installed = False
  choose('lat2v')
  sunny_models.set_primary('internal', lambda: True)  # An explicit later role selection wins.
  installed = True
  monkeypatch.setattr(sunny_models.library, 'boot_id', lambda: 'second')
  sunny_models.freeze_boot()
  assert not sunny_models.lat2v_request() and sunny_models.key_for(True, boot=True) == 'lat2v'
  assert sunny_models.internal_primary(True)


@pytest.mark.parametrize('invalid', ['drive', 'moving', 'stale_car', 'can_timeout', 'started', 'stale_device', 'stale_panda',
                                     'no_panda', 'unknown_panda', 'ignition_off', 'outputs_allowed', 'control_allowed', 'observer_released'])
def test_vehicle_powered_parking_needs_current_car_and_all_pandas(monkeypatch, invalid):
  from openpilot.selfdrive.alpamayo import carrot
  flags = {'IsOffroad', 'ForceOffroad', 'ForceOffroadActive', 'ForceOffroadObserver'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  sm = Subscribers(carState=car.CarState.new_message(canValid=True, gearShifter='park', standstill=True),
                   deviceState=log.DeviceState.new_message(started=False),
                   pandaStates=[log.PandaState.new_message(safetyModel=model, pandaType='tres', ignitionLine=(i == 0))
                                for i, model in enumerate(('silent', 'noOutput'))])
  sm.update = lambda timeout: None
  sm.seen = sm.valid = dict.fromkeys(sm, True)
  sm.logMonoTime = dict.fromkeys(sm, 10_000_000_000)
  monkeypatch.setattr(carrot, 'time', SimpleNamespace(monotonic=lambda: 10.))
  monkeypatch.setattr(carrot, 'parking_monitor', lambda: sm)
  assert strictly_parked(params, 'powered_park') and not strictly_parked(params, 'offroad')
  if invalid == 'drive': sm['carState'].gearShifter = 'drive'
  elif invalid == 'moving': sm['carState'].vEgoRaw = 2
  elif invalid == 'stale_car': sm.logMonoTime['carState'] -= 600_000_000
  elif invalid == 'can_timeout': sm['carState'].canTimeout = True
  elif invalid == 'started': sm['deviceState'].started = True
  elif invalid == 'stale_device': sm.logMonoTime['deviceState'] -= 2_000_000_000
  elif invalid == 'stale_panda': sm.logMonoTime['pandaStates'] -= 600_000_000
  elif invalid == 'no_panda': sm['pandaStates'].clear()
  elif invalid == 'unknown_panda': sm['pandaStates'][1].pandaType = 'unknown'
  elif invalid == 'ignition_off': sm['pandaStates'][0].ignitionLine = False
  elif invalid == 'outputs_allowed': sm['pandaStates'][1].safetyModel = 'hyundaiCanfd'
  elif invalid == 'control_allowed': sm['pandaStates'][1].controlsAllowed = True
  elif invalid == 'observer_released': flags.intersection_update({'IsOffroad'})
  assert not strictly_parked(params, 'powered_park')


def test_late_bridge_and_reconnect_wait_for_fresh_plans_and_idle_axes(monkeypatch, tmp_path):
  from openpilot.selfdrive.alpamayo import carrot
  from openpilot.selfdrive.modeld.helpers import action_model_identity
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  now = 10_000_000_000
  monkeypatch.setattr(carrot, 'time', SimpleNamespace(monotonic=lambda: now/1e9, monotonic_ns=lambda: now))
  pending = []
  def receive(sock):
    queued = pending.copy()
    pending.clear()
    return queued
  messaging = SimpleNamespace(sub_sock=lambda name: object(), drain_sock=receive)
  params = {}
  adapter = carrot.CarrotPlan(messaging, SimpleNamespace(put_bool=params.__setitem__))
  pose = SimpleNamespace(inputsOK=True, sensorsOK=True, posenetOK=True, orientationNED=SimpleNamespace(valid=True, z=0.))
  sm = Subscribers(carState=car.CarState.new_message(canValid=True, vEgo=10.),
                   livePose=pose, liveCalibration=SimpleNamespace(calStatus='calibrated'), carControl=car.CarControl.new_message())
  sm.valid, sm.updated, sm.logMonoTime = True, {'livePose': True}, {}
  local = log.ModelDataV2.Action.new_message(desiredAcceleration=.5)
  small = SimpleNamespace(usbgpu=False, key='cd210')
  def frame():
    nonlocal now
    now += 50_000_000
    pose.timestamp = sm.logMonoTime['carState'] = now
    if adapter.sock is not None and now % 250_000_000 == 0:
      q = now-100_000_000
      plan = SimpleNamespace(queryMonoTime=q, readyMonoTime=now, x=np.arange(1, 65), y=np.zeros(64),
                             yaw=np.zeros(64), reasoning='test')
      pending.append(SimpleNamespace(valid=True, logMonoTime=now, alpamayoPlan=plan))
    event = log.Event.new_message(valid=True)
    event.init('modelV2').action = local
    adapter.update(sm, event, local, .2, .3, .5)
    action = event.modelV2
    selected = action_model_identity(small, action.alpamayoQueryMonoTime)[1]
    assert action.action.desiredAcceleration == pytest.approx(.5 if selected == 'cd210' else 0.)
    return selected

  assert frame() == 'cd210'
  adapter.set_connected(True)
  first_socket = adapter.sock
  sm['carControl'].longActive = True
  assert {frame() for _ in range(90)} == {'cd210'}
  assert params['Lat2vWaitingDisengaged'] and not params['UsbGpuStartupFailed']
  adapter.set_connected(True)
  assert adapter.sock is first_socket
  sm['carControl'].longActive = False
  assert frame() == 'lat2v' and params['UsbGpuActive']
  assert not params['Lat2vWaitingDisengaged']
  adapter.set_connected(False)
  assert frame() == 'cd210' and not params['UsbGpuActive']
  adapter.set_connected(True)
  assert adapter.sock is not first_socket and adapter.selector.query == 0
  assert {frame() for _ in range(52)} == {'cd210'}
  assert 'lat2v' in [frame() for _ in range(40)]


def test_plan_socket_recovers_without_interrupting_the_local_model(monkeypatch, tmp_path):
  from openpilot.selfdrive.alpamayo import carrot
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  class IpcError(Exception):
    pass
  def unavailable(*args):
    raise IpcError('worker not ready')
  bus = SimpleNamespace(IpcError=IpcError, sub_sock=unavailable, drain_sock=unavailable)
  params = {}
  adapter = carrot.CarrotPlan(bus, SimpleNamespace(put_bool=params.__setitem__))
  adapter.set_connected(True)
  assert adapter.sock is None
  bus.sub_sock = lambda _: object()
  adapter.set_connected(True)
  assert adapter.sock is not None and params['UsbGpuLoading']
  adapter.update(None, None, None, .2, .3, .5)
  assert adapter.sock is None and not params['UsbGpuActive'] and not params['UsbGpuLoading']
