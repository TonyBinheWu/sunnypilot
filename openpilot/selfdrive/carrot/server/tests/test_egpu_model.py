import asyncio
from datetime import datetime
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.modeld.big_model_status import write_big_model_status


@pytest.fixture
def feature(monkeypatch, tmp_path):
  spec = importlib.util.spec_from_file_location(
    "openpilot.selfdrive.carrot.server.features.egpu_model_test",
    Path(__file__).parents[1] / "features/egpu_model.py",
  )
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  monkeypatch.setattr(module, "model_cache_dir", lambda: tmp_path)
  monkeypatch.setattr(module, "active_manifest", lambda: SimpleNamespace(model_id="old-model", sha256="a" * 64, size=100))
  monkeypatch.setattr(module, "active_model_compiled", lambda: True)
  return module


def payload(feature, engaged=False):
  return feature.build_status_payload(SimpleNamespace(get_bool=lambda key: key == "UsbGpuHardwareSeen" or (key == "IsEngaged" and engaged)))


@pytest.mark.parametrize('state,expected', [('waiting', 'recovering'), ('recovering', 'recovering'),
                                         ('ready', 'recovery_ready'), ('stopped', 'recovery_stopped')])
def test_live_recovery_status_overrides_old_failure_without_offering_reboot(feature, monkeypatch, state, expected):
  monkeypatch.setattr(feature, 'read_egpu_recovery', lambda: {'state': state, 'attempts': 1})
  params = SimpleNamespace(get_bool=lambda key: key in ('UsbGpuHardwareSeen', 'UsbGpuStartupFailed'))
  result = feature.build_status_payload(params)
  assert result['state'] == expected and result['error_code'] is None
  assert not result['can_restart'] and not result['active']


def test_connected_gpu_waits_for_first_output(feature, monkeypatch):
  flags = {'UsbGpuHardwareSeen', 'UsbGpuPresent', 'UsbGpuLoading', 'IsOnroad'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  monkeypatch.setattr(feature.sunny_models, 'key_for', lambda *args: None)
  monkeypatch.setattr(feature.sunny_models, 'internal_primary', lambda *args: False)
  waiting = feature.build_status_payload(params)
  assert waiting['state'] == 'gpu_warming' and not waiting['active']
  flags.add('UsbGpuStartupFailed')
  assert feature.build_status_payload(params)['state'] == 'error'
  flags.difference_update({'UsbGpuLoading', 'UsbGpuStartupFailed'})
  flags.add('UsbGpuActive')
  assert feature.build_status_payload(params)['active']


def test_sunny_boot_selection_takes_precedence_over_light_preset(feature, tmp_path, monkeypatch):
  sunny = feature.sunny_models
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  sunny.save('big', sunny.ETCW_CHOICE)
  sunny.freeze_boot()
  sunny.model_file(sunny.ETCW).touch()
  monkeypatch.setattr(feature, 'active_manifest', lambda: pytest.fail('legacy preset consulted for sunny graph'))
  flags = {'UsbGpuHardwareSeen', 'UsbGpuLoading', 'UsbGpuPresent', 'IsOnroad'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  card = feature.build_status_payload(params)
  assert card['model_id'] == sunny.ETCW and card['state'] == 'gpu_warming'
  assert card['display_name'] == sunny.catalog()[sunny.ETCW_CHOICE]['name']
  assert not card['active'] and not card['can_restart']
  for runtime in (None, {'source': 'internal', 'id': 'cd210'}, {'source': 'jetlink', 'id': sunny.ETCW},
                  {'source': 'usbGpu', 'id': 'light-speed-2'}):
    feature.published_status(card, runtime)
    assert not card['active']
    assert card['alternate_source'] == (runtime['source'] if runtime else None)
  feature.published_status(card, {'source': 'usbGpu', 'id': sunny.ETCW})
  assert card['active'] and card['state'] == 'installed' and card['alternate_source'] is None
  flags.discard('UsbGpuLoading')
  flags.add('UsbGpuStartupFailed')
  card = feature.build_status_payload(params)
  assert not card['active'] and card['state'] == 'error'
  sunny.model_file(sunny.ETCW).unlink()
  assert feature.build_status_payload(params)['error_code'] == 'model_missing'


@pytest.mark.parametrize('stage,exc,reason', [
  ('load', RuntimeError('Chestnut interlock: no startup headroom'), 'power_guard'),
  ('load', RuntimeError('Chestnut power watchdog stopped worker'), 'power_watchdog'),
  ('inference', RuntimeError('Chestnut power watchdog stopped worker (bus busy)'), 'watchdog_bus_busy'),
  ('inference', RuntimeError('Chestnut power watchdog stopped worker (supply fault)'), 'watchdog_supply_fault'),
  ('load', RuntimeError('lat2v-3 failed 20 Hz startup check'), 'cadence'),
  ('load', RuntimeError('output 2 differs from the compile-time reference frame'), 'reference'),
  ('load', RuntimeError('sunnypilot model or camera kernel checksum mismatch'), 'checksum'),
  ('load', MemoryError(), 'memory'),
  ('inference', TimeoutError(), 'timeout'),
  ('inference', ValueError('private_path'), 'unknown'),
])
def test_sunny_diagnostics_bound_to_this_boot_and_selection(feature, tmp_path, monkeypatch, stage, exc, reason):
  from openpilot.selfdrive.carrot.server.services.native_diagnostics import model_summary
  sunny, models = feature.sunny_models, feature.driving_models
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(sunny.library, 'boot_id', lambda: 'current')
  sunny.save('big', sunny.LAT2V_3)
  sunny.freeze_boot()
  sunny.model_file(sunny.LAT2V_3).touch()
  sunny.mark_load(True, sunny.LAT2V_3, stage=stage, reason=sunny.failure_code(exc), before_first_output=True, inference_elapsed_ms=54)
  sunny.mark_load(False, None)
  assert sunny.failure_info(sunny.ETCW) == {}
  card = payload(feature)
  summary = model_summary(card)
  assert summary['failure_stage'] == stage and summary['failure_reason'] == reason
  assert summary['model_id'] == sunny.LAT2V_3 and summary['error_code'] == 'runtime'
  assert 'private_path' not in (sunny.directory() / 'load-status.json').read_text()
  monkeypatch.setattr(models, 'device_params', lambda: SimpleNamespace(get_bool=lambda key: False))
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', SimpleNamespace(get_usbgpu_device=lambda: None))
  monkeypatch.setattr(feature, 'usb_link_diagnostics', lambda port: {})
  monkeypatch.setattr(feature, 'active_manifest', lambda: pytest.fail('legacy model selected'))
  request = SimpleNamespace(query={'sha256': card['sha256']}, app={models.PUBLISHED_MODEL: SimpleNamespace(read=lambda _: None)})
  report = json.loads(asyncio.run(feature.api_diagnostics(request)).text)
  assert report['model_id'] == sunny.LAT2V_3 and report['failure']['failure_reason'] == reason
  if stage == 'inference':
    assert report['failure']['before_first_output'] is True and report['failure']['inference_elapsed_ms'] == 54
    sunny.mark_load(True, sunny.LAT2V_3, stage=stage, reason=reason, before_first_output=False, inference_elapsed_ms=75)
    assert sunny.failure_info(sunny.LAT2V_3)['before_first_output'] is False
    sunny.mark_load(True, sunny.LAT2V_3, stage=stage, reason=reason, before_first_output='private_path', inference_elapsed_ms=150000)
    assert sunny.failure_info(sunny.LAT2V_3) == {'failure_stage': stage, 'failure_reason': reason}
  else:
    assert 'inference_elapsed_ms' not in report['failure'] and 'before_first_output' not in report['failure']
  assert 'private_path' not in json.dumps(report)
  monkeypatch.setattr(sunny.library, 'boot_id', lambda: 'next')
  assert sunny.failure_info(sunny.LAT2V_3) == {}
  monkeypatch.setattr(sunny.library, 'boot_id', lambda: 'current')
  sunny.mark_load(True, None)
  assert 'failure_reason' not in payload(feature)
  assert asyncio.run(feature.api_diagnostics(request)).status == 404


@pytest.mark.parametrize('key', ['alpamayo-2-edge-c4', 'alpamayo-2-edge-c4-r2'])
def test_shadow_only_reports_current_ram_stop_but_never_claims_active(feature, monkeypatch, key):
  from openpilot.selfdrive.carrot.server.services.native_diagnostics import model_summary
  sunny = feature.sunny_models
  monkeypatch.setattr(sunny, 'key_for', lambda *args, **kw: key)
  monkeypatch.setattr(sunny, 'internal_primary', lambda *args: False)
  monkeypatch.setattr(sunny, 'lat2v_ready', lambda _: True)
  monkeypatch.setattr(sunny, 'edge_shadow_only', lambda _: True)
  attempt = dict(started_ns=10, gpu_startup=dict(stage='loading_adapter'))
  failed = {**attempt, 'supervisor-error': dict(type='ResourceShortage', resource='system_ram')}
  monkeypatch.setattr(feature, 'lat2v_attempt_history', lambda *_: (attempt, failed))
  card = payload(feature)
  summary = model_summary(card)
  assert summary['model_id'] == key and summary['shadow_only'] and not card['active']
  assert summary['last_health_stop'] == 'system_ram' and summary['gpu_stage'] == 'loading_adapter'
  attempt.update(started_ns=30)
  assert 'last_health_stop' not in model_summary(payload(feature))


def test_etcw_fallback_failure_does_not_implicate_requested_edge_model(feature, tmp_path, monkeypatch):
  from openpilot.selfdrive.carrot.server.services.native_diagnostics import model_summary
  sunny = feature.sunny_models
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  sunny.library.atomic_json(sunny.directory() / 'boot.json', dict(boot=sunny.library.boot_id(), big=sunny.EDGE_R2, drive_big=sunny.ETCW))
  sunny.model_file(sunny.ETCW).touch()
  sunny.mark_load(True, sunny.ETCW, stage='load', reason='timeout')
  summary = model_summary(payload(feature))
  assert summary['model_id'] == sunny.ETCW and summary['fallback_for'] == sunny.EDGE_R2
  assert summary['failure_reason'] == 'timeout'


def test_active_gpu_wins_over_recovery_status(feature, monkeypatch):
  monkeypatch.setattr(feature, 'read_egpu_recovery', lambda: {'state': 'ready'})
  params = SimpleNamespace(get_bool=lambda key: key in ('UsbGpuHardwareSeen', 'UsbGpuActive'))
  result = feature.build_status_payload(params)
  assert result['active'] and result['recovery'] == {}


def test_completed_model_change_does_not_inherit_another_recovery_status(feature, monkeypatch):
  monkeypatch.setattr(feature, 'read_egpu_recovery', lambda: {'state': 'stopped', 'model_sha256': 'b' * 64, 'failure_code': 'usb'})
  card = payload(feature)
  assert card['state'] == 'compiled' and card['recovery'] == {}


def test_reading_requires_a_fresh_valid_model_message(monkeypatch):
  from openpilot import cereal
  from openpilot.cereal import log
  from openpilot.selfdrive.carrot.server import driving_models

  now = 3_000_000_000
  reader = driving_models.PublishedModel()
  event = log.Event.new_message(logMonoTime=now, valid=True)
  model = event.init('modelV2')
  model.actionModelId = 'sunny-28-24-b42fec8f40'
  model.actionModelSource = 'usbGpu'
  available = []
  monkeypatch.setattr(cereal, 'messaging', SimpleNamespace(sub_sock=lambda *a, **kw: object(),
                      recv_one_or_none=lambda sock: available.pop() if available else None), raising=False)
  monkeypatch.setattr(driving_models.time, 'monotonic_ns', lambda: now)
  with log.Event.from_bytes(event.to_bytes()) as decoded:
    available.append(decoded)
    assert reader.read(False) == {'source': 'usbGpu', 'id': model.actionModelId}
  now += 1_000_000_000
  assert reader.read(False) is None
  event.logMonoTime, event.valid = now, False
  available.append(event)
  assert reader.read(False) is None
  event.valid = True
  available.append(event)
  assert reader.read(False)['source'] == 'usbGpu'
  assert reader.read(True) is None and reader.read(False) is None


def test_installed_package_must_match_the_published_action(feature):
  card = {'sha256': 'a' * 64, 'display_name': 'N16 Nav', 'model_id': 'legacy-n16', 'active': True}
  sunny = {'source': 'usbGpu', 'id': 'sunny-28-24-b42fec8f40'}
  assert feature.published_status(card, sunny) == sunny and not card['active']
  for length in (16, 64):
    result = feature.published_status(card, {'source': 'usbGpu', 'id': 'a' * length})
    assert result['name'] == 'N16 Nav' and card['active']
  feature.published_status(card, {'source': 'jetlink', 'id': 'a' * 64})
  assert not card['active']
  assert feature.published_status(card, None) is None and not card['active']


@pytest.mark.parametrize("state", ["checking", "downloading", "verifying", "compiling", "error"])
@pytest.mark.parametrize("sha", ["a" * 64, "b" * 64])
def test_update_phase_is_not_hidden_by_compiled_model(feature, tmp_path, state, sha):
  write_big_model_status(tmp_path, state, model_id="updating-model", sha256=sha,
                         downloaded_bytes=0, total_bytes=200, detail="current update")
  result = payload(feature)
  assert result["state"] == state
  assert result["model_id"] == "updating-model"
  assert result["sha256"] == sha
  assert result["compiled"] is False
  assert result["downloaded_bytes"] == 0
  assert result["total_bytes"] == 200
  assert result["progress"] == 0
  assert result["detail"] == "current update"
  assert result["can_restart"] is (state == "error" and sha == "a" * 64)


def test_downloading_model_becomes_ready_then_compiled(feature, monkeypatch, tmp_path):
  new = SimpleNamespace(model_id="new-model", sha256="b" * 64, size=200)
  write_big_model_status(tmp_path, "downloading", model_id=new.model_id, sha256=new.sha256,
                         downloaded_bytes=50, total_bytes=200)
  result = payload(feature)
  assert (result["state"], result["progress"], result["compiled"], result["can_restart"]) == ("downloading", 25, False, False)

  # Verification finishes before the downloader replaces its status record.
  monkeypatch.setattr(feature, "active_manifest", lambda: new)
  monkeypatch.setattr(feature, "active_model_compiled", lambda: False)
  write_big_model_status(tmp_path, "verifying", model_id=new.model_id, sha256=new.sha256,
                         downloaded_bytes=200, total_bytes=200)
  assert payload(feature)["state"] == "verifying"
  write_big_model_status(tmp_path, "ready", model_id=new.model_id, sha256=new.sha256,
                         downloaded_bytes=200, total_bytes=200)
  result = payload(feature)
  assert (result["state"], result["progress"], result["compiled"], result["can_restart"]) == ("ready", 100, False, True)
  assert payload(feature, engaged=True)["can_restart"] is False
  write_big_model_status(tmp_path, "waiting_for_ignition", model_id=new.model_id, sha256=new.sha256)
  assert payload(feature)["state"] == "waiting_for_ignition"
  write_big_model_status(tmp_path, "compiling", model_id=new.model_id, sha256=new.sha256)
  assert payload(feature)["can_restart"] is False
  monkeypatch.setattr(feature, "active_model_compiled", lambda: True)
  assert payload(feature)["state"] == "compiling"
  write_big_model_status(tmp_path, "compiled", model_id=new.model_id, sha256=new.sha256)
  result = payload(feature)
  assert (result["state"], result["compiled"], result["can_restart"]) == ("compiled", True, False)


@pytest.mark.parametrize("state", ["ready", "waiting_for_ignition", "compiled"])
def test_other_models_status_cannot_offer_compilation(feature, tmp_path, state):
  write_big_model_status(tmp_path, state, model_id="new-model", sha256="b" * 64)
  result = payload(feature)
  assert result["state"] == "checking"
  assert result["compiled"] is False
  assert result["can_restart"] is False
  assert result["downloaded_bytes"] == 0
  assert result["total_bytes"] == 0


def test_missing_compiled_artifact_downgrades_saved_compiled_status(feature, monkeypatch, tmp_path):
  write_big_model_status(tmp_path, "compiled", model_id="old-model", sha256="a" * 64)
  monkeypatch.setattr(feature, "active_model_compiled", lambda: False)
  result = payload(feature)
  assert (result["state"], result["compiled"], result["can_restart"]) == ("ready", False, True)


def test_unidentified_update_does_not_borrow_old_model_details(feature, tmp_path):
  write_big_model_status(tmp_path, "checking")
  result = payload(feature)
  assert result["state"] == "checking"
  assert result["model_id"] is None
  assert result["sha256"] is None
  assert result["total_bytes"] == 0
  assert result["compiled"] is False


def test_downloading_card_does_not_inherit_installed_models_runtime_error(feature, tmp_path, monkeypatch):
  write_big_model_status(tmp_path, 'downloading', model_id='new-model', sha256='b' * 64)
  monkeypatch.setattr(feature, 'read_egpu_recovery', lambda: {'state': 'stopped'})
  params = SimpleNamespace(get_bool=lambda key: key in {'UsbGpuHardwareSeen', 'UsbGpuStartupFailed'})
  card = feature.build_status_payload(params)
  assert (card['state'], card['error_code'], card['recovery']) == ('downloading', None, {})


def test_no_status_uses_verified_active_model(feature):
  result = payload(feature)
  assert result["model_id"] == "old-model"
  assert result["state"] == "compiled"
  assert result["compiled"] is True
  assert result["progress"] == 100


def test_card_hidden_without_egpu_history(feature):
  assert feature.build_status_payload(SimpleNamespace(get_bool=lambda _key: False)) == {"ok": True, "available": False}


@pytest.mark.parametrize('state', ['waiting_for_network', 'installing'])
def test_auto_delivery_explains_failure_without_requesting_reboot(feature, tmp_path, state):
  write_big_model_status(tmp_path, state, sha256='a' * 64, error_code='dns', detail='resolver unavailable',
                         retry_count=2, retry_in_seconds=30)
  result = payload(feature)
  assert result['state'] == state
  assert result['error_code'] == 'dns' and result['retry_in_seconds'] == 30
  assert not result['can_restart']


def test_installed_runtime_is_not_claimed_to_be_running(feature, tmp_path):
  write_big_model_status(tmp_path, 'installed', sha256='a' * 64)
  result = payload(feature)
  assert result['state'] == 'installed' and result['compiled']
  assert not result['active'] and not result['can_restart']


def test_runtime_failure_overrides_stale_successful_installation(feature, tmp_path):
  write_big_model_status(tmp_path, 'compiled', sha256='a' * 64)
  result = feature.build_status_payload(SimpleNamespace(get_bool=lambda k: k in {'UsbGpuHardwareSeen', 'UsbGpuStartupFailed'}))
  assert result['state'] == 'error' and result['error_code'] == 'runtime'


def test_current_failure_explained_but_never_overrides_active_gpu(feature, monkeypatch):
  monkeypatch.setattr(feature, 'current_failure', lambda *args: {'error_code': 'timeout', 'worker': {'stage': 'output_read'}})
  flags = {'UsbGpuHardwareSeen', 'UsbGpuStartupFailed'}
  params = SimpleNamespace(get_bool=lambda key: key in flags)
  result = feature.build_status_payload(params)
  assert result['error_code'] == 'timeout' and result['detail'] == 'Last worker stage: output_read'
  flags.add('UsbGpuActive')
  result = feature.build_status_payload(params)
  assert result['active'] and result['error_code'] != 'timeout'


@pytest.mark.parametrize('marker', [False, True])
def test_rejected_model_never_offers_ineffective_compile_restart(feature, tmp_path, marker):
  write_big_model_status(tmp_path, 'error', sha256='a' * 64, error_code='rejected' if not marker else 'runtime')
  if marker:
    folder = tmp_path / 'precompiled' / ('a' * 64)
    folder.mkdir(parents=True)
    (folder / 'rejected').write_text('a' * 64)
  assert not payload(feature)['can_restart']


def test_compile_restart_rejects_blocked_model_without_reboot(feature, monkeypatch, tmp_path):
  writes = []
  params = SimpleNamespace(get_bool=lambda key: key == 'UsbGpuHardwareSeen', put_bool=lambda *args: writes.append(args))
  monkeypatch.setattr(feature, 'HAS_PARAMS', True)
  monkeypatch.setattr(feature, 'Params', lambda: params)
  write_big_model_status(tmp_path, 'error', sha256='a' * 64, error_code='rejected')
  assert asyncio.run(feature.api_compile_restart(None)).status == 409
  assert not writes


@pytest.mark.parametrize('boot, scope, parked', [('today', 'previous', False), ('yesterday', 'current', True), ('', 'unknown', True)])
def test_diagnostic_download_preserves_original_failure_after_reboot(feature, tmp_path, monkeypatch, boot, scope, parked):
  from openpilot.selfdrive.modeld import egpu_worker_progress
  models = feature.driving_models
  monkeypatch.setattr(egpu_worker_progress, 'boot_identity', lambda: boot)
  monkeypatch.setattr(models, 'device_params', lambda: SimpleNamespace(get_bool=lambda key: parked and key == 'IsOffroad'))
  active = {'source': 'internal', 'id': 'other-model'}
  bridge = SimpleNamespace(get_usbgpu_device=lambda: None if parked else SimpleNamespace(speed_mbps=5000, sysfs_name='4-1'))
  monkeypatch.setattr(feature, 'usb_link_diagnostics', lambda port: {'port': port} if port else {})
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', bridge)
  reader = SimpleNamespace(read=lambda offroad: None if offroad else active)
  request = SimpleNamespace(query={'sha256': 'a' * 64}, app={models.PUBLISHED_MODEL: reader})
  folder = tmp_path / 'precompiled' / ('a' * 64)
  folder.mkdir(parents=True)
  (folder / 'installed.json').write_text(json.dumps({'pickle': {'sha256': 'b' * 64}}))
  failure = {'pickle_sha256': 'b' * 64, 'boot_id': 'yesterday', 'rejected': True,
             'phase': 'inference', 'error': 'ValueError: invalid precompiled model output'}
  (folder / 'last_failure.json').write_text(json.dumps(failure | {'unrelated_private_data': 'do not export'}))
  response = asyncio.run(feature.api_diagnostics(request))
  assert response.status == 200 and response.headers['Cache-Control'] == 'no-store'
  assert 'attachment' in response.headers['Content-Disposition']
  data = json.loads(response.text)
  assert data['failure'] == {**failure, 'boot_scope': scope, 'error_code': 'runtime', 'runtime_sha256': None}
  assert data['current_action'] == (None if parked else active) and data['offroad'] == parked
  assert data['bridge_mbps'] == (None if parked else 5000) and datetime.fromisoformat(data['exported_at']).utcoffset().total_seconds() == 0
  assert data['usb_link'] == ({} if parked else {'port': '4-1'})
  request.query['sha256'] = 'c' * 64
  assert asyncio.run(feature.api_diagnostics(request)).status == 404
  request.query.clear()  # legacy unqualified URL on a generic model
  (folder / 'installed.json').write_text(json.dumps({'pickle': {'sha256': 'c' * 64}}))
  assert asyncio.run(feature.api_diagnostics(request)).status == 404


def test_lat2v_export_distinguishes_pending_request_from_current_driver(feature, tmp_path, monkeypatch):
  from openpilot.selfdrive.alpamayo import install
  models = feature.driving_models
  monkeypatch.setattr(models, 'device_params', lambda: None)
  monkeypatch.setattr(models, 'selection_status', lambda _: dict(boot={'large': 'etcw'}, next={'large': 'etcw'}, offroad=False,
                      lat2v_park_block='offroad', lat2v_install={'state': 'preparing'}))
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(install, 'complete', lambda: True)
  monkeypatch.setattr(install, 'replay_passed', lambda: False)
  bridge = SimpleNamespace(get_usbgpu_device=lambda: SimpleNamespace(speed_mbps=5000, sysfs_name='4-2'))
  monkeypatch.setattr(feature, 'usb_link_diagnostics', lambda port: {'port': port})
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', bridge)
  (tmp_path/'replay-result.json').write_text('{"old":"result"}')
  monkeypatch.setattr(install, 'STATUS', tmp_path/'status.json')
  install.STATUS.write_text('{"step":"waiting_egpu","time":100,"voltage_mv":685,"current_ma":1,"power_fault":false}')
  previous = tmp_path/'output'/'old-123'
  previous.mkdir(parents=True)
  (previous/'worker-error.json').write_text('{"type":"ValueError","detail":"failed during initialization","time_ns":456}')
  current = {'source': 'usbGpu', 'id': 'sunny-28-24-b42fec8f40'}
  monkeypatch.setattr(feature, 'lat2v_process_snapshot', lambda parked: (None, current))
  request = SimpleNamespace(query={}, app={models.PUBLISHED_MODEL: SimpleNamespace(read=lambda _: current)})
  response = asyncio.run(feature.api_lat2v_diagnostics(request))
  data = json.loads(response.text)
  assert data['current_action'] == current and data['installation']['state'] == 'preparing'
  assert data['package_complete'] and not data['gpu_replay_passed'] and data['replay'] is None
  assert data['parked_replay_power'] == {'time': 100, 'voltage_mv': 685, 'current_ma': 1, 'power_fault': False}
  assert data['last_worker_attempt'] is None
  assert data['last_failed_worker_attempt']['worker-error']['detail'] == 'failed during initialization'
  assert data['last_failed_worker_attempt']['same_boot'] is False
  assert data['bridge_mbps'] == 5000 and 'lat2v-diagnostics.json' in response.headers['Content-Disposition']
  assert data['usb_link'] == {'port': '4-2'}
  monkeypatch.setattr(feature, '_lat2v_card', lambda: True)
  legacy = asyncio.run(feature.api_diagnostics(request))
  assert json.loads(legacy.text) == data and 'lat2v-diagnostics.json' in legacy.headers['Content-Disposition']


def test_lat2v_ready_and_engaged_is_not_a_failed_gpu(feature, monkeypatch):
  from openpilot.selfdrive.alpamayo import install
  monkeypatch.setattr(feature, '_lat2v_card', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: True)
  flags = {'UsbGpuHardwareSeen', 'Lat2vWaitingDisengaged', 'IsEngaged'}
  card = feature.build_status_payload(SimpleNamespace(get_bool=flags.__contains__))
  assert card['state'] == 'waiting_disengaged' and not card['active'] and card['error_code'] is None
  feature.published_status(card, {'source': 'internal', 'id': 'cd210'})
  assert card['state'] == 'waiting_disengaged' and not card['active']
  feature.published_status(card, {'source': 'usbGpu', 'id': 'lat2v'})
  assert card['state'] == 'installed' and card['active']


def test_lat2v_diagnostics_select_one_boot_and_omit_private_crash_data(feature, tmp_path):
  from openpilot.selfdrive.alpamayo.shadowd import record_failure
  for folder in ['earlier-999', 'boot-20', 'boot-9']:
    (tmp_path/folder).mkdir()
  assert feature.lat2v_attempt_history(tmp_path, 'other') == (None, None)
  with pytest.raises(ValueError) as exc:
    raise ValueError('test error')
  record_failure(tmp_path/'boot-20', 'worker', exc.value)
  (tmp_path/'boot-9'/'ready.json').write_text('{}')
  attempt, failure = feature.lat2v_attempt_history(tmp_path, 'boot')
  assert attempt['started_ns'] == 20 and not attempt['warmup_completed']
  assert attempt['worker-error']['detail'] == 'test error'
  assert failure == {**attempt, 'same_boot': True}
  (tmp_path/'boot-30').mkdir()
  latest, retained = feature.lat2v_attempt_history(tmp_path, 'boot')
  assert latest == {'started_ns': 30, 'warmup_completed': False} and retained == failure
  assert feature.lat2v_attempt_history(tmp_path, 'new', include_previous_boot=True) == (None, {**failure, 'same_boot': False})
  (tmp_path/'report.json').write_text(json.dumps({'event': {'name': 'alpamayod', 'exitcode': 1, 'time': 123,
                                                           'dongle_id': 'private'}, 'payload': {'private': True}}))
  assert feature.recent_process_exits(tmp_path) == [{'name': 'alpamayod', 'exit_code': 1, 'unix_time': 123}]


def test_lat2v_card_distinguishes_failed_retried_and_ready_attempts(feature, tmp_path, monkeypatch):
  from openpilot.common import big_model_catalog
  from openpilot.selfdrive.alpamayo import install
  monkeypatch.setattr(feature, '_lat2v_card', lambda: True)
  monkeypatch.setattr(install, 'ready', lambda: True)
  monkeypatch.setattr(install, 'ROOT', tmp_path)
  monkeypatch.setattr(big_model_catalog, 'boot_id', lambda: 'current')
  params = SimpleNamespace(get_bool={'UsbGpuHardwareSeen', 'UsbGpuLoading'}.__contains__)
  def state():
    return feature.build_status_payload(params)['state']
  output = tmp_path/'output'
  failed = output/'previous-100'
  failed.mkdir(parents=True)
  (failed/'worker-error.json').write_text('{"time_ns": 102}')
  assert state() == 'lat2v_warming'
  failed.rename(output/'current-100')
  assert state() == 'lat2v_unavailable'
  retry = output/'current-200'
  retry.mkdir()
  assert state() == 'lat2v_retrying'
  gpu = {'stage': 'device_verified', 'arch': 'gfx1200', 'vram_bytes': 8176 << 20, 'time_ns': 250}
  (retry/'gpu-startup.json').write_text(json.dumps(dict(gpu, private='excluded')))
  assert feature.build_status_payload(params)['gpu_stage'] == 'device_verified'
  assert feature.lat2v_attempt_history(output, 'current')[0]['gpu_startup'] == gpu
  marker = output/'current-100'/'supervisor-error.json'
  def stopped(detail):
    marker.write_text(json.dumps(dict(type='WorkerStopped', detail=detail, time_ns=102)))
  stopped('Device health stopped inference')
  assert feature.build_status_payload(params)['last_health_stop'] == 'unspecified'
  stopped('Device health stopped inference: wideRoadCameraState frequency out of range')
  timed_out = SimpleNamespace(get_bool={'UsbGpuHardwareSeen', 'UsbGpuStartupFailed'}.__contains__)
  card = feature.build_status_payload(timed_out)
  assert (card['state'], card['last_health_stop']) == ('lat2v_unavailable', 'wideRoadCameraState')
  stopped('Device health stopped inference: deviceState thermalStatus=red')
  assert feature.build_status_payload(params)['last_health_stop'] == 'deviceState thermalStatus'
  stopped('Inference worker exited')
  assert feature.build_status_payload(params)['last_health_stop'] is None
  marker.write_text(json.dumps(dict(type='RuntimeError', detail='Shadow resource reserve reached', time_ns=102)))
  assert feature.build_status_payload(params)['last_health_stop'] == 'ram_or_disk'
  for resource in ('system_ram', 'recording_disk'):
    failure = dict(type='ResourceShortage', resource=resource, available_bytes=123, required_bytes=456, time_ns=102)
    marker.write_text(json.dumps(dict(failure, private='excluded')))
    assert feature.build_status_payload(params)['last_health_stop'] == resource
    assert feature.lat2v_attempt_history(output, 'current')[1]['supervisor-error'] == failure
  stopped('Small-model health stopped inference: modelV2 invalid or stale')
  assert feature.build_status_payload(params)['last_health_stop'] == 'modelV2'
  (retry/'ready.json').write_text('{}')
  assert state() == 'lat2v_waiting_plan'
  card = feature.build_status_payload(params)
  feature.published_status(card, {'source': 'usbGpu', 'id': 'lat2v'})
  assert card['active'] and card['state'] == 'installed'
  assert card['gpu_stage'] is None
  (output/'current-90000000000').mkdir()
  assert feature.build_status_payload(timed_out)['gpu_stage'] is None
  assert feature.build_status_payload(timed_out)['last_health_stop'] is None
  assert state() == 'lat2v_warming'


@pytest.mark.parametrize('age,wanted', [(0, True), (2_000_000_000, False)])
def test_process_snapshot_keeps_exit_separate_from_action(feature, monkeypatch, age, wanted):
  from openpilot import cereal
  from openpilot.cereal import log
  now = 3_000_000_000
  manager = log.Event.new_message(logMonoTime=now-age, valid=True)
  manager.init('managerState').processes = [{'name': 'alpamayod', 'shouldBeRunning': True, 'running': False, 'exitCode': 1},
                                           {'name': 'modeld', 'shouldBeRunning': True, 'running': True}]
  model = log.Event.new_message(logMonoTime=now, valid=True)
  model.init('modelV2').actionModelSource = 'internal'
  model.modelV2.actionModelId = 'cd210'
  bus = SimpleNamespace(sub_sock=lambda service, **kw: service, recv_one={'managerState': manager, 'modelV2': model}.get)
  monkeypatch.setattr(cereal, 'messaging', bus, raising=False)
  monkeypatch.setattr(feature.time, 'monotonic_ns', lambda: now)
  state, action = feature.lat2v_process_snapshot(False)
  assert action == {'id': 'cd210', 'source': 'internal'}
  assert (state['not_running'] if state else None) == ([{'name': 'alpamayod', 'exit_code': 1}] if wanted else None)
  assert feature.lat2v_process_snapshot(True)[1] is None


@pytest.mark.parametrize('flag', [None, 'IsOnroad', 'IsEngaged', 'UsbGpuActive', 'UsbGpuLoading', 'no_offroad'])
def test_retry_api_schedules_only_offroad_without_deleting_evidence_or_rebooting(feature, monkeypatch, tmp_path, flag):
  from openpilot.selfdrive.modeld import egpu_rejection
  from openpilot.selfdrive.modeld.egpu_usb_wait import LIGHT_SPEED_RUNTIME_SHA
  monkeypatch.setattr(egpu_rejection, 'boot_identity', lambda: 'boot-now')
  folder = tmp_path / 'precompiled' / ('a' * 64)
  folder.mkdir(parents=True)
  (folder / 'installed.json').write_text(json.dumps({'pickle': {'sha256': 'a' * 64}, 'runtime': {'sha256': LIGHT_SPEED_RUNTIME_SHA}}))
  (folder / 'rejected').write_text('a' * 64)
  failure = {'pickle_sha256': 'a' * 64, 'rejected': True, 'boot_id': 'old', 'phase': 'boot_validation',
             'error': 'RuntimeError: AMD failed with -7\nRuntimeError: Device hang detected'}
  (folder / 'last_failure.json').write_text(json.dumps(failure))
  original = {p.name: p.read_bytes() for p in folder.iterdir()}
  flags = {'UsbGpuHardwareSeen', 'IsOffroad'}
  if flag == 'no_offroad':
    flags.remove('IsOffroad')
  elif flag:
    flags.add(flag)
  writes = []
  params = SimpleNamespace(get_bool=lambda key: key in flags, put_bool=lambda *args: writes.append(args))
  monkeypatch.setattr(feature, 'HAS_PARAMS', True)
  monkeypatch.setattr(feature, 'Params', lambda: params)
  class Request:
    async def json(self): return {'sha256': 'a' * 64}
  status = feature.build_status_payload(params)
  assert status['rejection']['reason'] == 'device_restart_required'
  assert status['rejection']['can_request'] == (flag is None)
  response = asyncio.run(feature.api_retry_verification(Request()))
  assert response.status == (200 if flag is None else 409)
  assert not writes
  assert all((folder / name).read_bytes() == data for name, data in original.items())
  assert (folder / egpu_rejection.REQUEST).exists() == (flag is None)
  if flag is None:
    assert feature.build_status_payload(params)['rejection']['retry_pending']


@pytest.mark.parametrize('body', [{'sha256': 'b' * 64}, {'sha256': '../../test'}, {}, [], {'sha256': 'a' * 64, 'force': True}])
def test_retry_api_rejects_stale_model_and_unexpected_payload(feature, monkeypatch, body):
  monkeypatch.setattr(feature, 'HAS_PARAMS', True)
  monkeypatch.setattr(feature, 'Params', lambda: None)
  class Request:
    async def json(self): return body
  assert asyncio.run(feature.api_retry_verification(Request())).status == 409


def test_rejection_cannot_be_attributed_to_another_downloading_model(feature, tmp_path):
  folder = tmp_path / 'precompiled' / ('a' * 64)
  folder.mkdir(parents=True)
  (folder / 'rejected').write_text('a' * 64)
  write_big_model_status(tmp_path, 'downloading', sha256='b' * 64)
  result = payload(feature)
  assert result['state'] == 'downloading' and not result['rejection']['blocked']

def test_library_only_allows_curated_selection_even_offroad(feature, monkeypatch, tmp_path):
  from openpilot.common import big_model_catalog as C
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(C, 'boot_id', lambda: 'same-boot')
  C.freeze_boot()
  monkeypatch.setattr(feature, 'HAS_PARAMS', True)
  monkeypatch.setattr(feature, 'Params', lambda: SimpleNamespace(get_bool=lambda key: key == 'IsOnroad'))
  class Request:
    def __init__(self, action, model): self.body = {'action': action, 'model': model}
    async def json(self): return self.body
  response = asyncio.run(feature.api_library(Request('select', 'flip-flop')))
  assert response.status == 200
  value = json.loads(response.body)['library']
  assert value['selected'] == 'flip-flop' and value['effective'] == 'n16' and value['reboot_required']
  assert asyncio.run(feature.api_library(Request('delete', 'md-v3'))).status == 409
  monkeypatch.setattr(feature, 'Params', lambda: SimpleNamespace(get_bool=lambda key: key == 'IsOffroad'))
  assert asyncio.run(feature.api_library(Request('delete', 'n16'))).status == 409
  assert asyncio.run(feature.api_library(Request('delete', 'md-v3'))).status == 409
  assert asyncio.run(feature.api_library(Request('restore', 'md-v3'))).status == 409
  assert asyncio.run(feature.api_library(Request('select', '../../anything'))).status == 409


def test_library_maintenance_runs_off_request_thread_and_stops(feature, monkeypatch):
  from aiohttp import web
  calls = []
  monkeypatch.setattr(feature, 'maintain_library_once', lambda: calls.append('run'))
  app = web.Application()
  feature.register(app)
  assert feature.library_maintenance in app.cleanup_ctx
  async def run():
    context = feature.library_maintenance(app)
    await anext(context)
    for _ in range(100):
      if calls:
        break
      await asyncio.sleep(.01)
    assert calls == ['run']
    await context.aclose()
    await asyncio.sleep(.01)
    assert calls == ['run']
  asyncio.run(run())


@pytest.mark.parametrize('block', ['IsOnroad', 'IsEngaged', 'ForceOffroad', 'ForceOffroadActive'])
def test_retired_observer_weights_reclaimed_only_while_parked(tmp_path, monkeypatch, block):
  from openpilot.selfdrive.modeld import model_library

  monkeypatch.setattr(model_library, 'RETIRED_OBSERVER_DIR', tmp_path)
  monkeypatch.setattr(model_library.C, 'catalog', lambda: {})
  files = [tmp_path / name for name in model_library.RETIRED_OBSERVER_WEIGHTS]
  other = tmp_path / 'my-model.gguf'
  for path in [*files, other]:
    path.write_bytes(b'cached')
  flags = {'IsOffroad': True, block: True}
  params = SimpleNamespace(get_bool=lambda k: flags.get(k, False))
  model_library.reconcile_retired(params)
  assert all(path.is_file() for path in files)
  flags[block] = False
  model_library.reconcile_retired(params)
  model_library.reconcile_retired(params)
  assert all(not path.exists() for path in files) and other.read_bytes() == b'cached'


def test_library_retired_entry_cannot_be_selected(feature, monkeypatch, tmp_path):
  from openpilot.common import big_model_catalog as C
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  models = C.catalog()
  models['md-v3']['retired'] = True
  monkeypatch.setattr(C, 'catalog', lambda: models)
  class Request:
    async def json(self): return {'action': 'select', 'model': 'md-v3'}
  assert asyncio.run(feature.api_library(Request())).status == 409
  assert not (tmp_path / 'selection.json').exists()


def test_tw_status_distinguishes_shared_weights_and_fallback(feature, monkeypatch, tmp_path):
  from openpilot.common import sunny_models as sunny
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  sunny.save('big', sunny.ETCW_TW)
  sunny.freeze_boot()
  sunny.model_file(sunny.ETCW).touch()
  flags = {'UsbGpuHardwareSeen', 'UsbGpuPresent', 'UsbGpuActive'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  for source, key in [('usbGpu', sunny.ETCW), ('internal', 'cd210'), ('usbGpu', sunny.ETCW_TW)]:
    card = feature.build_status_payload(params)
    assert card['model_id'] == sunny.ETCW_TW
    feature.published_status(card, {'source': source, 'id': key})
    assert card['active'] == (key == sunny.ETCW_TW)


def test_device_local_download_routes(feature, monkeypatch, tmp_path):
  from aiohttp import web
  from aiohttp.test_utils import TestClient, TestServer
  from openpilot.common import sunny_models as sunny
  from openpilot.selfdrive.carrot.server import driving_models
  flags = {'IsOffroad'}
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(driving_models, 'device_params', lambda: SimpleNamespace(get_bool=flags.__contains__))
  weights = sunny.model_file(sunny.ETCW)
  weights.parent.mkdir()
  weights.write_bytes(b'weights')
  async def run():
    app = web.Application()
    driving_models.register(app)
    path = '/api/driving-models/downloads'
    body = {'model': sunny.ETCW}
    async with TestClient(TestServer(app)) as client:
      assert (await (await client.get(path)).json())['models'][0]['bytes'] == 7
      assert (await client.post(path+'/remove', json=body, headers={'Sec-Fetch-Site':'cross-site'})).status == 403
      flags.add('IsOnroad')
      assert (await client.post(path+'/remove', json=body)).status == 409
      assert weights.is_file()
      flags.remove('IsOnroad')
      assert (await client.post(path+'/remove', json={'model':'../'})).status == 409
      assert (await client.post(path+'/remove', json=body)).status == 200
      assert (await (await client.get(path)).json()) == {'models': []}
  asyncio.run(run())


def test_web_model_selector_without_egpu(feature, monkeypatch, tmp_path):
  from aiohttp import web
  from aiohttp.test_utils import TestClient, TestServer
  from threading import Event
  from openpilot.common import sunny_models as sunny
  from openpilot.selfdrive.carrot.server import driving_models

  flags = {'IsOffroad': True, 'DrivingSceneView': -1}
  params = SimpleNamespace(get_bool=lambda k: bool(flags.get(k)), get=lambda k, **_: flags.get(k), put=flags.__setitem__)
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(driving_models, 'device_params', lambda: params)
  monkeypatch.setattr(sunny, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(feature, 'Params', lambda: params)
  monkeypatch.setattr(feature, 'HAS_PARAMS', True)
  monkeypatch.setattr(feature, 'maintain_library_once', lambda: None)
  entered, resume = Event(), Event()
  def install(offroad, progress):
    progress('downloading', 'tinygrad.zip', 1048576, None)
    entered.set()
    assert resume.wait(5)
    if not offroad():
      raise ValueError('Ignition changed')
  monkeypatch.setattr(sunny, 'install_runtime', install)
  monkeypatch.setattr(sunny, 'warp_url', lambda *_: 'fixture')
  monkeypatch.setattr(sunny, 'download', lambda *_: None)
  sunny.freeze_boot()

  async def run():
    app = web.Application()
    feature.register(app)
    async with TestClient(TestServer(app)) as client:
      async def change(field, value):
        return await client.post('/api/driving-models/selection', json={'field': field, 'value': value})
      async def state():
        status = await (await client.get('/api/egpu/model')).json()
        assert status['available'] is False
        return status['library']['selector']
      models = (await (await client.get('/api/driving-models/catalog')).json())['models']
      groups = {size: [r['id'] for r in models if r['source'] == 'sunnypilot' and r['size'] == size] for size in ('small', 'large')}
      assert (len(groups['small']), len(groups['large'])) == (81, 31)
      assert {row['id']: row['size'] for row in models if row['source'] == 'comma.ai'} == {
        sunny.op10.SCARAB: 'small', sunny.op10.SPRINGBOK: 'large'}
      assert {sunny.ETCW_TW, sunny.ETCW_DUAL, sunny.ETCW_FOVEATED, sunny.ETCW_COMPACT} <= set(groups['large'])
      assert {sunny.catalog()[k]['speed_width'] for k in groups['small'] if 'speed_width' in sunny.catalog()[k]} == {1, 162}
      variant, = [r for r in models if r.get('source_model') == sunny.ETCW]
      assert variant['id'] in groups['large'] and variant['id'] != sunny.ETCW
      assert sunny.ETCW in groups['large']
      candidate, = [r for r in models if r['id'] == sunny.LAT2V_3]
      assert candidate['id'] in groups['large'] and not candidate.get('source_model')
      assert [r['id'] for r in models if r['size'] == 'small' and r['source'] == 'carrot-wip'] == ['cd210', 'mrlv2', 'rebel']
      assert (await state())['scene'] == -1
      assert (await change('scene', 2)).status == 200 and (await state())['scene'] == 2
      assert (await change('scene', True)).status == 409
      assert (await change('primary', 'internal')).status == 200
      assert (await state())['next']['primary'] == 'internal' and (await state())['boot']['primary'] == 'auto'
      assert (await change('large', groups['small'][0])).status == 409
      assert (await change('small', '../../model')).status == 409
      assert (await change('primary', 'vla')).status == 409
      assert (await change('vla_observer', 'on')).status == 409
      assert 'vla_observer' not in await state()
      assert app[driving_models.PREPARATION].task is None
      for flag, block in (('ForceOffroad', 'forced_offroad'), ('ForceOffroadActive', 'forced_offroad'),
                          ('IsEngaged', 'engaged'), ('IsOnroad', 'offroad')):
        flags[flag] = True
        assert (await state())['lat2v_park_block'] == block
        result = await change('large', sunny.LAT2V)
        if block == 'forced_offroad':
          assert result.status == 202 and (await result.json())['lat2v_install'] == {'state': 'waiting_offroad'}
          assert (await state())['next']['large'] == sunny.LAT2V and (await state())['boot']['large'] == 'n16'
        else:
          assert result.status == 409 and (await result.json())['park_block'] == block
        assert app[driving_models.PREPARATION].task is None
        flags[flag] = False
      assert (await state())['lat2v_park_block'] is None
      assert (await change('large', groups['large'][0])).status == 202
      assert await asyncio.to_thread(entered.wait, 5)
      try:
        assert (await state())['job']['state'] == 'preparing'
        assert (await state())['job']['progress'] == {'phase': 'downloading', 'file': 'tinygrad.zip', 'received': 1048576, 'total': None}
        assert (await change('small', 'cd210')).status == 409
        flags['IsOnroad'] = True
      finally:
        resume.set()
      await app[driving_models.PREPARATION].task
      assert (await state())['job']['state'] == 'failed' and (await state())['next']['large'] == sunny.LAT2V
      assert (await change('small', 'cd210')).status == 409
      flags['IsOnroad'] = False
      for size in ('large', 'small'):
        assert (await change(size, groups[size][0])).status == 202
        await app[driving_models.PREPARATION].task
        selected = await state()
        assert selected['job']['state'] == 'saved' and selected['next'][size] == groups[size][0]
        assert selected['boot'][size] != selected['next'][size]
      for choice in (sunny.LAT2V_3, sunny.ETCW_CHOICE):
        assert (await change('large', choice)).status == 202
        await app[driving_models.PREPARATION].task
        selected = await state()
        assert selected['job']['state'] == 'saved' and selected['next']['large'] == choice
        assert selected['boot']['large'] == 'n16'
      assert (await change('large', 'flip-flop')).status == 202
      await app[driving_models.PREPARATION].task
      assert (await state())['next'] == {'primary': 'auto', 'small': groups['small'][0], 'large': 'flip-flop'}
      assert not (await state())['lat2v_install']
      result = await change('large', sunny.LAT2V)
      assert result.status == 202 and (await result.json())['lat2v_install'] == {'state': 'queued'}
      queued = await state()
      assert queued['lat2v_install'] == {'state': 'queued'} and queued['next']['large'] == sunny.LAT2V
      request_id = sunny.lat2v_request()['id']
      assert (await change('large', sunny.LAT2V)).status == 202 and sunny.lat2v_request()['id'] == request_id
      sunny.update_lat2v_request(request_id, 'preparing')
      assert (await state())['lat2v_install']['state'] == 'preparing'
      sunny.update_lat2v_request(request_id, 'saved', verified=lambda: True)
      saved = await state()
      assert not saved['lat2v_install'] and saved['next']['large'] == 'lat2v'
      assert saved['boot']['large'] == 'n16' and saved['next']['primary'] == 'auto'
      from openpilot.selfdrive.alpamayo import install as lat2v_install
      monkeypatch.setattr(lat2v_install, 'ready', lambda: True)
      result = await change('large', sunny.LAT2V)
      assert result.status == 200
      assert (await result.json())['job'] == {'state': 'saved', 'model': sunny.LAT2V}
      assert not sunny.lat2v_request()
      monkeypatch.setattr(sunny, 'lat2v_supported', lambda: False)
      assert (await change('large', sunny.LAT2V)).status == 409
      assert not (await state())['lat2v_install']
  asyncio.run(run())


@pytest.mark.parametrize('speeds,state,expected', [
  ([], 'installed', 'not_detected'), ([], 'waiting_power', 'not_detected'), ([480], 'compiled', 'slow_usb'),
  ([10000], 'waiting_power', 'waiting_power'), ([10000], 'installed', 'installed'), ([], 'gpu_warming', 'gpu_warming'), ([], 'error', 'error')])
def test_card_names_the_missing_connection_only_while_the_car_is_on(feature, monkeypatch, speeds, state, expected):
  from openpilot.common import chestnut_usb
  monkeypatch.setattr(chestnut_usb, 'get_usbgpu_devices', lambda: [SimpleNamespace(speed_mbps=speed) for speed in speeds])
  monkeypatch.setattr(feature.sunny_models, 'internal_primary', lambda _boot: False)
  onroad, offroad = (SimpleNamespace(get_bool=lambda key, on=on: on and key == 'IsOnroad') for on in (True, False))

  def shown(params=onroad, runtime=None, **values):
    card = {'state': state, 'active': False, **values}
    feature.connection_state(card, params, runtime)
    return card['state']

  assert shown() == shown(runtime={'source': 'internal'}) == expected
  assert shown(offroad) == shown(active=True) == shown(runtime={'source': 'jetlink'}) == state
  monkeypatch.setattr(feature.sunny_models, 'internal_primary', lambda _boot: True)
  assert shown() == state


@pytest.mark.parametrize('reason,state,code,expected', [
  ('bridge voltage', 'installed', None, 'low_voltage'), ('Panda voltage', 'error', 'runtime', 'low_voltage'),
  ('high voltage', 'error', 'runtime', 'error'), ('bridge budget', 'installed', None, 'installed'), (None, 'error', 'runtime', 'error'), ('bridge voltage', 'error', 'model_missing', 'error')])
def test_card_says_when_low_vehicle_voltage_stopped_the_egpu(feature, monkeypatch, reason, state, code, expected):
  from openpilot.common import chestnut_usb
  monkeypatch.setattr(chestnut_usb, 'get_usbgpu_devices', lambda: [SimpleNamespace(speed_mbps=5000)])
  monkeypatch.setattr(feature.sunny_models, 'internal_primary', lambda _boot: False)
  monkeypatch.setattr(feature, 'watchdog_reason', lambda: reason)
  card = {'state': state, 'active': False, 'error_code': code}
  feature.connection_state(card, SimpleNamespace(get_bool=lambda key: key == 'IsOnroad'), None)
  assert card['state'] == expected and card['error_code'] == (None if expected == 'low_voltage' else code)
