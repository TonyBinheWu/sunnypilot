"""ETCW power selection and worker boundaries, without opening USB or writing device settings."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from openpilot.common import chestnut_usb as usb, sunny_models as library
from openpilot.selfdrive.modeld import egpu_power_guard as guard, precompiled_worker, sunny_worker
from openpilot.sunnypilot.modeld_v2.inference import Inference
from tools.dual_track import sunny_worker as replay


@pytest.fixture
def supply(tmp_path, monkeypatch):
  monkeypatch.setattr(guard.policy, 'C4', True)
  monkeypatch.setattr(guard.policy, 'PHYSICAL', True)
  monkeypatch.setattr(guard, 'STANDARD_ONLY', False)
  monkeypatch.setattr(guard, 'TRIP', tmp_path / 'trip')
  monkeypatch.setattr(guard.policy, 'PROFILE', tmp_path / 'rating')
  monkeypatch.setattr(guard.policy, 'direct_rating', lambda: None)
  monkeypatch.setattr(os, 'environ', os.environ.copy())
  monkeypatch.delenv('AM_POWER_LIMIT', raising=False)
  monkeypatch.delenv('AM_PERF_LEVEL', raising=False)
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  link = SimpleNamespace(speed_mbps=5000, product='custom ed4e39b7-CLEAN')
  sample = usb.UsbGpuPowerStatus(12500, 2000, False)
  monkeypatch.setattr(usb, 'get_usbgpu_device', lambda: link)
  monkeypatch.setattr(usb, 'get_usbgpu_power_status', lambda timeout_ms: sample)
  return link


@pytest.mark.parametrize('rating,cap', [(None, 100), (120, 74), (150, 95), (180, 100)])
def test_stock_or_more_restrictive_supply(supply, monkeypatch, rating, cap):
  monkeypatch.setattr(guard.policy, 'direct_rating', lambda: rating)
  assert guard.configure_etcw_load() == (cap, rating or guard.Supply.STOCK)
  assert os.environ['AM_POWER_LIMIT'] == str(cap)
  assert not guard.policy.PROFILE.exists()
  if rating is None:
    assert guard.power_limit() == 0
    with pytest.raises(guard.PowerFault):
      guard.configure_guarded_load()


@pytest.mark.parametrize('error', ['absent', 'changed', 'firmware', 'slow', 'low', 'high', 'zero', 'margin', 'fault',
                                    'trip', 'cleared', 'unreadable', 'invalid', 'override', 'performance', 'standard'])
def test_no_stock_bypass(supply, monkeypatch, error):
  if error == 'absent':
    monkeypatch.setattr(usb, 'get_usbgpu_device', lambda: None)
  elif error == 'changed':
    monkeypatch.setattr(usb, 'get_usbgpu_device', iter([supply, None]).__next__)
  elif error == 'firmware':
    supply.product = 'custom unknown'
  elif error == 'slow':
    supply.speed_mbps = 480
  elif error in ('low', 'high', 'zero', 'margin', 'fault'):
    mv = {'low': 11899, 'high': 16001}.get(error, 12500)
    ma = {'zero': 0, 'margin': 8000}.get(error, 2000)
    monkeypatch.setattr(usb, 'get_usbgpu_power_status', lambda timeout_ms: usb.UsbGpuPowerStatus(mv, ma, error == 'fault'))
  elif error == 'trip':
    guard.TRIP.touch()
  elif error == 'unreadable':
    monkeypatch.setattr(type(guard.policy.PROFILE), 'lstat', Mock(side_effect=PermissionError))
  elif error in ('cleared', 'invalid'):
    guard.policy.PROFILE.write_bytes(b'0\n' if error == 'cleared' else b'100\n')
  elif error == 'override':
    monkeypatch.setenv('AM_POWER_LIMIT', '150')
  elif error == 'performance':
    monkeypatch.setenv('AM_PERF_LEVEL', 'high')
  elif error == 'standard':
    monkeypatch.setattr(guard.policy, 'C4', False)
  with pytest.raises(guard.PowerFault):
    guard.configure_etcw_load()
  assert os.getenv('AM_POWER_LIMIT') == ('150' if error == 'override' else None)


@pytest.mark.parametrize('worker,key', [(sunny_worker, k) for k in (
  library.ETCW, library.ETCW_CHOICE, library.LAT2V_3, library.ETCW_TW, library.ETCW_DUAL, library.ETCW_FOVEATED, library.ETCW_COMPACT)] +
  [(replay, library.ETCW), (replay, library.ETCW_CHOICE), (replay, library.LAT2V_3)])
def test_guard_before_driver_and_after_checksum(worker, key, supply, monkeypatch, tmp_path):
  events = []
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda: events.append('owner'))
  monkeypatch.setattr(library, 'digest', lambda p: 'bad')
  with pytest.raises(ValueError, match='checksum'):
    worker.load_engine(key, 1344, 760)
  assert not events
  monkeypatch.setattr(library, 'digest', lambda p: library.WARPS[p.name][0] if p.name in library.WARPS else library.catalog()[key]['sha256'])
  guard.TRIP.touch()
  with pytest.raises(guard.PowerFault):
    worker.load_engine(key, 1344, 760)
  assert events == ['owner']
  guard.TRIP.unlink()
  package = tmp_path / 'runtime' / 'tinygrad'
  package.mkdir(parents=True)
  (package / '__init__.py').write_text("import os\nraise RuntimeError('PPT ' + os.environ['AM_POWER_LIMIT'])\n")
  monkeypatch.setattr(library, 'runtime', lambda: package.parent)
  monkeypatch.setattr(sys, 'path', sys.path.copy())
  monkeypatch.delitem(sys.modules, 'tinygrad', raising=False)
  with pytest.raises(RuntimeError, match='PPT 74' if key == library.LAT2V_3 else 'PPT 100'):
    worker.load_engine(key, 1344, 760)
  assert events == ['owner', 'owner']


@pytest.mark.parametrize('rates,expected', [([500, 3000], 1000), ([500, 900], 900), ([], None), ([1200], None), ([0], None)])
def test_lat2v3_only_lowers_graphics_ceiling(rates, expected):
  smu = SimpleNamespace(smu_mod=SimpleNamespace(PPCLK_GFXCLK=2, PPSMC_MSG_SetSoftMaxByFreq=11),
                        read_clocks=Mock(return_value={2: rates}), _send_msg=Mock())
  device = SimpleNamespace(arch='gfx1200', iface=SimpleNamespace(dev_impl=SimpleNamespace(smu=smu)))
  monitor = SimpleNamespace(check=Mock(), cap=74)
  if expected is None:
    with pytest.raises(guard.PowerFault):
      guard.limit_etcw_boost(device, monitor, library.LAT2V_3)
    smu._send_msg.assert_not_called()
  else:
    guard.limit_etcw_boost(device, monitor, library.LAT2V_3)
    smu._send_msg.assert_called_once_with(11, (2 << 16) | expected, timeout=20)
    assert monitor.check.call_count == 2


@pytest.mark.parametrize('key,direct,apply', [(library.ETCW, guard.Supply.STOCK, True),
                                              (library.ETCW_CHOICE, guard.Supply.STOCK, True),
                                              (library.ETCW, 150, False), (library.ETCW_TW, guard.Supply.STOCK, False)])
def test_stock_etcw_boost_scope(key, direct, apply):
  smu = SimpleNamespace(smu_mod=SimpleNamespace(PPCLK_GFXCLK=1, PPSMC_MSG_SetSoftMaxByFreq=10),
                        read_clocks=Mock(return_value={1: [500, 3000]}), _send_msg=Mock())
  device = SimpleNamespace(arch='gfx1200', iface=SimpleNamespace(dev_impl=SimpleNamespace(smu=smu)))
  monitor = SimpleNamespace(check=Mock(), cap=100, direct=direct)
  guard.limit_etcw_boost(device, monitor, key)
  if apply:
    smu._send_msg.assert_called_once_with(10, (1 << 16) | 1300, timeout=20)
  else:
    smu._send_msg.assert_not_called()


def test_fp32_startup_keeps_stock_supply_and_input_trip(supply):
  cap, profile = guard.configure_etcw_load(lat2v3=True)
  assert (cap, profile, os.environ['AM_POWER_LIMIT']) == (74, guard.Supply.STOCK, '74')
  assert guard.board_budget_uw(profile) == 105_000_000
  with pytest.raises(guard.PowerFault, match='headroom'):
    guard.BridgeWatchdog(lambda: (12500, 8000, False), profile, clock=lambda: 1)
  with pytest.raises(guard.PowerFault, match='PPT readback'):
    guard.PowerGuard(cap, lambda: (12500, 4000, False), lambda: 100, pytest.fail, direct=profile, clock=lambda: 1)


def test_trip_and_thermal_derate(supply):
  cap, direct = guard.configure_etcw_load()
  readings = iter([100, 85])
  lower = Mock()
  sample = Mock(return_value=(12500, 2000, False))
  g = guard.PowerGuard(cap, sample, lambda: next(readings), lower, direct=direct, clock=lambda: 0.)
  assert g.last['stock'] is True
  sample.return_value = (12500, 7600, False)
  g.check()
  lower.assert_called_once_with(85)
  assert g.last['ppt_w'] == 85
  sample.return_value = (11899, 2000, False)
  with pytest.raises(guard.PowerFault):
    g.check()
  assert guard.TRIP.exists()
  with pytest.raises(guard.PowerFault):
    guard.configure_etcw_load()


def test_etcw_guard_blocks_submission_and_reset(supply):
  adapter = Mock(is_native=True, numpy_inputs={})
  engine = Inference(adapter, {'big': True, 'generation': 11})
  engine.guard = Mock()
  engine.guard.check.side_effect = guard.PowerFault('latched')
  with pytest.raises(guard.PowerFault):
    engine.run({}, {}, {})
  with pytest.raises(guard.PowerFault):
    engine.reset()
  adapter.copy_frames.assert_not_called()
  adapter.reset_warmup_buffers.assert_not_called()


@pytest.mark.parametrize('change', ['ok', 'cleared', 'lower', 'trip', 'stale', 'thermal', 'readback', 'arch', 'handle'])
def test_etcw_attach_revalidates_supply_and_uses_owner_watchdog(supply, monkeypatch, change):
  cap, profile = guard.configure_etcw_load()
  owner = SimpleNamespace(handle=42)
  smu = SimpleNamespace(smu_mod=SimpleNamespace(PPSMC_MSG_GetPptLimit=51), _send_msg=Mock(return_value=95 if change == 'readback' else cap))
  device = SimpleNamespace(arch='gfx1201' if change == 'arch' else 'gfx1200',
                           iface=SimpleNamespace(dev_impl=SimpleNamespace(smu=smu), pci_dev=SimpleNamespace(usb=SimpleNamespace(usb=owner))))
  monkeypatch.setitem(sys.modules, 'tinygrad.runtime.autogen', SimpleNamespace(libusb=object()))
  monkeypatch.setattr(usb, 'verified_handle', lambda link, _: link is owner and change != 'handle')
  monkeypatch.setattr(guard, 'smu_metrics', lambda chip: (90 if change == 'thermal' else 70, 65, 60))
  watch = Mock()
  watch.return_value.latest.return_value = (12500, 2000, False)
  monkeypatch.setattr(guard, 'NativeBridgeWatchdog', watch)
  if change == 'lower':
    monkeypatch.setattr(guard.policy, 'direct_rating', lambda: 120)
  elif change == 'cleared':
    guard.policy.PROFILE.write_bytes(b'0\n')
  elif change == 'trip':
    guard.TRIP.touch()
  elif change == 'stale':
    watch.return_value.latest.side_effect = guard.PowerFault('stale bridge watchdog')
  if change != 'ok':
    with pytest.raises(guard.PowerFault):
      guard.attach(device, cap, expected_direct=profile)
    if change in ('stale', 'thermal', 'readback'):
      assert guard.TRIP.exists()
    else:
      watch.assert_not_called()
  else:
    monitor = guard.attach(device, cap, expected_direct=profile)
    watch.assert_called_once_with(owner, supply, guard.Supply.STOCK)
    smu._send_msg.assert_called_once_with(51, 0, read_back_arg=True, timeout=10)
    assert monitor.last['stock'] and monitor.last['ppt_w'] == 100 and monitor.link_mbps == 5000


def test_full_view_blocks_before_sampling():
  from openpilot.sunnypilot.modeld_v2.tw_runtime import FullViewInference
  engine = FullViewInference.__new__(FullViewInference)
  engine.sampler = Mock()
  engine.guard = Mock()
  engine.guard.check.side_effect = guard.PowerFault('stale')
  with pytest.raises(guard.PowerFault):
    engine.run({}, {}, {})
  engine.sampler.sample.assert_not_called()


def test_only_verified_etcw_replay_gets_stock(supply, monkeypatch):
  from openpilot.sunnypilot.modeld_v2.foveation import _chestnut
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda: None)
  gpu = SimpleNamespace(is_usb=True, arch='gfx1200')
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device={'AMD': gpu}))
  attach = Mock()
  monkeypatch.setattr(guard, 'attach', attach)
  _chestnut.cache_clear()
  try:
    with pytest.raises(guard.PowerFault):
      _chestnut()
    attach.assert_not_called()
    assert _chestnut(etcw=True) is attach.return_value
    assert _chestnut(etcw=True) is attach.return_value
    attach.assert_called_once_with(gpu, 100, expected_direct=guard.Supply.STOCK)
  finally:
    _chestnut.cache_clear()


@pytest.mark.parametrize('case', ['ok', 'slow', 'spike', 'error', 'missing'])
@pytest.mark.parametrize('key', [library.LAT2V_3, library.ETCW])
def test_etcw_admission(case, monkeypatch, key):
  import numpy as np
  durations = [.06 if case == 'slow' else .03] * 20
  if case == 'spike':
    durations[2] = .16
  ticks = iter(t for i, dt in enumerate(durations) for t in (i, i + dt))
  monkeypatch.setattr(sunny_worker, 'time', SimpleNamespace(monotonic=lambda: next(ticks)))
  engine, device = Mock(), Mock()
  device.error_state.host.view.return_value = [int(case == 'error')]
  engine.run.return_value = {} if case == 'missing' else {'action': np.zeros((1, 2))}
  if case == 'ok':
    sunny_worker.check_etcw_cadence(engine, {}, {}, {}, device, key)
    assert engine.run.call_count == 20
  else:
    with pytest.raises(RuntimeError):
      sunny_worker.check_etcw_cadence(engine, {}, {}, {}, device, key)


def test_lat2v3_self_check_precedes_fusion(monkeypatch):
  from openpilot.sunnypilot.modeld_v2 import helpers
  header = {'check': None}
  monkeypatch.setattr(helpers, 'read_parts', lambda _: ({'run': (header, b'')}, {}))
  jit, extend, monitor = Mock(), Mock(), Mock()
  monkeypatch.setattr(helpers, 'PlainJit', jit)
  with pytest.raises(ValueError, match='Missing'):
    sunny_worker.load_lat2v3('path', extend, monitor)
  jit.assert_not_called()
  header['check'] = {'outputs': [1, 2, 3, 4], 'output_container': 'output_buffers'}
  jit.side_effect = helpers.ArtifactMismatch('bad output')
  with pytest.raises(helpers.ArtifactMismatch):
    sunny_worker.load_lat2v3('path', extend, monitor)
  assert jit.call_args.kwargs['verify'] is True
  extend.assert_not_called()


def test_lat2v3_reuses_only_immutable_buffers_after_verification(monkeypatch):
  from openpilot.sunnypilot.modeld_v2 import helpers
  header = {'check': {'outputs': [1, 2, 3, 4], 'output_container': 'output_buffers'}}
  monkeypatch.setattr(helpers, 'read_parts', lambda _: ({'run': (header, b'')}, {}))
  weights = {('mapped', 'AMD'): False, ('AMD', 'float', 16, 4): object()}
  def build(graph, blob, *, shared, verify=True):
    if graph is header:
      assert verify and not shared
      shared.update(weights)
      shared[object()] = object()
    else:
      assert graph == 'fused' and shared == weights
      return 'ready'
  monkeypatch.setattr(helpers, 'PlainJit', build)
  monitor = Mock()
  result = sunny_worker.load_lat2v3('path', lambda *_: {'run': ('fused', b'')}, monitor)
  assert result == {'run': 'ready'} and monitor.check.call_count == 2
