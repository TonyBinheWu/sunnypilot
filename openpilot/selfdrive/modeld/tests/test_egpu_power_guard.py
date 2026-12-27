import ctypes
import importlib.util
import json
from pathlib import Path
import struct
import sys
import time
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.modeld import egpu_power_guard as guard
from openpilot.selfdrive.modeld import precompiled_model


@pytest.mark.parametrize('mv,valid,kind,age,trip', [(11899, True, 'tres', 0, True), (11900, True, 'tres', 0, False),
                                                 (0, True, 'unknown', 0, False), (11000, False, 'tres', 0, False),
                                                 (11500, True, 'tres', -1, False), (11500, True, 'tres', 1_000_000_001, False)])
def test_auxiliary_is_a_fresh_veto_only(mv, valid, kind, age, trip):
  class Bus(dict):
    pass
  bus = Bus(peripheralState=SimpleNamespace(voltage=mv, pandaType=kind))
  bus.valid, bus.logMonoTime = {'peripheralState': valid}, {'peripheralState': 2_000_000_000-age}
  closed = []
  model = SimpleNamespace(close=lambda: closed.append(True), failed=False)
  if trip:
    with pytest.raises(guard.PowerFault):
      guard.check_auxiliary_voltage(bus, model, 2_000_000_000)
  else:
    guard.check_auxiliary_voltage(bus, model, 2_000_000_000)
  assert bool(closed) is model.failed is trip


@pytest.mark.parametrize('bad', [(11900, 0, False), (11899, 2000, False), (12000, 200, True), (14000, 7500, False),
                                 (14000, 7600, False), (13000, -200, False), (None, 100, False), (12000, 1, None),
                                 (12000, True, False), (12000, float('nan'), False), (16001, 100, False)])
def test_trip_latches_and_drops_last_sample(bad):
  samples = iter([(11900, 7000, False), bad, (12500, 100, False)])
  monitor = guard.PowerGuard(90, lambda: next(samples), lambda: 90, pytest.fail)
  with pytest.raises(guard.PowerFault):
    monitor.check()
  assert monitor.last is None
  with pytest.raises(guard.PowerFault, match='latched'):
    monitor.check()


@pytest.mark.parametrize('cap', [0, 91, -1, 150, 90.0, None, True])
def test_rejects_uncapped_and_non_integer_profiles(cap):
  with pytest.raises(guard.PowerFault):
    guard.PowerGuard(cap, pytest.fail, pytest.fail, pytest.fail)


def test_derate_must_be_confirmed_and_never_automatically_reverses():
  commands = [90]
  samples = iter([(12500, 1000, False), (12500, 8000, False), (12500, 200, False)])
  monitor = guard.PowerGuard(90, lambda: next(samples), lambda: commands[-1], commands.append)
  monitor.check()
  assert monitor.last == {'bridge_mv': 12500, 'bridge_w': 100., 'ppt_w': 85}
  monitor.check()
  assert commands == [90, 85] and monitor.cap == 85


@pytest.mark.parametrize('fault', ['drift', 'late', 'unplug', 'derate', 'slow_readback'])
def test_power_watchdog(fault):
  now = [0.]
  def sample():
    if now[0]:
      if fault == 'unplug':
        raise OSError
      if fault == 'late':
        now[0] += .006
      if fault == 'derate':
        return 12500, 8000, False
    return 12000, 5000, False
  def read():
    if now[0] and fault == 'slow_readback':
      now[0] += .04
    return 144 if now[0] and fault == 'drift' else 90
  monitor = guard.PowerGuard(90, sample, read, lambda w: None, lambda: now[0])
  now[0] = 1.1
  with pytest.raises(guard.PowerFault):
    monitor.check()
  assert monitor.tripped


def test_owner_handle_and_short_read(monkeypatch):
  monkeypatch.setenv('CARROT_SOCKET_WATTS', '150')
  monkeypatch.setattr(guard, 'socket_sample', lambda rating: guard.MeterReading(time.monotonic_ns(), 14000, 5500))
  calls = []
  def transfer(handle, direction, command, value, index, buf, length, timeout):
    assert (handle, direction, command, value, index, length, timeout) == (42, 192, 192, 0, 0, 8, 5)
    calls.append('read')
    struct.pack_into('<HhB', buf, 0, 12000, 4500, 0)
    return 8 if len(calls) == 1 else 4
  monkeypatch.setitem(sys.modules, 'tinygrad.runtime.autogen', SimpleNamespace(libusb=SimpleNamespace(libusb_control_transfer=transfer)))
  smu = SimpleNamespace(smu_mod=SimpleNamespace(PPSMC_MSG_GetPptLimit=51), _send_msg=lambda *a, **kw: 90)
  monkeypatch.setattr('openpilot.common.chestnut_usb.verified_handle', lambda usb, _: usb.handle == 42)
  usb = SimpleNamespace(product='custom ed4e39b7-CLEAN', handle=42)
  device = SimpleNamespace(arch='gfx1200', iface=SimpleNamespace(dev_impl=SimpleNamespace(smu=smu),
                           pci_dev=SimpleNamespace(usb=SimpleNamespace(usb=usb))))
  monkeypatch.setattr(guard, 'smu_metrics', lambda owner: (67, 68, 51))
  monitor = guard.attach(device, 90)
  assert monitor.last['bridge_w'] == 54
  assert monitor.last['socket_uw'] == 77_000_000
  with pytest.raises(guard.PowerFault, match='missing bridge'):
    monitor.check()


def test_worker_timeout_does_not_quarantine_artifact(tmp_path):
  (tmp_path / 'installed.json').write_text('{"pickle":{"sha256":"abc"}}')
  assert not precompiled_model.record_failure(tmp_path / 'model.pkl', TimeoutError('USB timeout'), 'inference')
  assert not (tmp_path / 'rejected').exists()


def test_offline_guard_rejects_excess_ppt_before_sampling():
  for power in (guard.MAX_PPT_W + 1, 144):
    with pytest.raises(guard.PowerFault, match='invalid PPT'):
      guard.PowerGuard(power, pytest.fail, pytest.fail, pytest.fail)


@pytest.mark.parametrize('kind', ['absent', 'slow', 'old', 'missing', 'overload', 'fault', 'good'])
def test_preflight_requires_one_powered_current_bridge(monkeypatch, kind):
  monkeypatch.setenv('CARROT_SOCKET_WATTS', '150')
  monkeypatch.setattr(guard, 'socket_sample', lambda rating: guard.MeterReading(time.monotonic_ns(), 14000, 5500))
  # Load the real detector without importing the Linux-only Tici GPIO stack.
  path = Path(__file__).resolve().parents[3] / 'system/hardware/usbgpu.py'
  spec = importlib.util.spec_from_file_location('openpilot.system.hardware.usbgpu', path)
  assert spec and spec.loader
  usbgpu = importlib.util.module_from_spec(spec)
  monkeypatch.setitem(sys.modules, spec.name, usbgpu)
  spec.loader.exec_module(usbgpu)
  bridge = SimpleNamespace(speed_mbps=480 if kind == 'slow' else 5000,
                           product='old' if kind == 'old' else f'custom {usbgpu.USBGPU_FW_VERSION}-CLEAN')
  monkeypatch.setattr(usbgpu, 'get_usbgpu_device', lambda: None if kind == 'absent' else bridge)
  requests = []
  def sample(timeout_ms):
    requests.append(timeout_ms)
    if kind != 'missing':
      return usbgpu.UsbGpuPowerStatus(12500, 8000 if kind == 'overload' else 3000, kind == 'fault')
  monkeypatch.setattr(usbgpu, 'get_usbgpu_power_status', sample)
  if kind == 'good':
    guard.preflight()
  else:
    with pytest.raises(guard.PowerFault):
      guard.preflight()
  assert requests == ([] if kind in ('absent', 'slow', 'old') else [20])


@pytest.mark.parametrize('after', [
  guard.MeterReading(1_000_000_000, 12500, 4000),  # expires during enumeration
  guard.MeterReading(1_050_000_000, 12500, 8000),  # startup reserve used up
  guard.MeterReading(1_050_000_000, 11899, 4000),
])
def test_meter_rechecked_after_bridge_enumeration(monkeypatch, after):
  monkeypatch.setenv('CARROT_SOCKET_WATTS', '150')
  samples = iter([guard.MeterReading(1_000_000_000, 12500, 4000), after])
  monkeypatch.setattr(guard, 'socket_sample', lambda rating: next(samples))
  clock = [1_000_000_000]
  monkeypatch.setattr(guard, 'time', SimpleNamespace(monotonic_ns=lambda: clock[0]))
  def sample(timeout_ms):
    clock[0] += 50_000_000
    return SimpleNamespace(voltage_mv=12500, current_ma=4000, fault=False)
  stub = SimpleNamespace(get_usbgpu_device=lambda: SimpleNamespace(speed_mbps=5000, product='current'),
                         get_usbgpu_power_status=sample, is_current_usbgpu_firmware=lambda product: True)
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', stub)
  with pytest.raises(guard.PowerFault, match='socket'):
    guard.preflight()


def test_manual_diagnostic_cannot_load_before_power_check(monkeypatch):
  from openpilot.selfdrive.modeld import precompiled_worker
  order = []
  def refuse():
    order.append('preflight')
    raise guard.PowerFault('unverified supply')
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda: order.append('lock'))
  monkeypatch.setattr(guard, 'preflight', refuse)
  with pytest.raises(guard.PowerFault, match='unverified supply'):
    guard.diagnostic_load()
  assert order == ['lock', 'preflight']


@pytest.mark.parametrize('rating', [None, '', '120', '149', '151', '150.0', '200'])
def test_no_unrated_external_start(monkeypatch, rating):
  monkeypatch.delenv('CARROT_SOCKET_WATTS', raising=False)
  if rating is not None:
    monkeypatch.setenv('CARROT_SOCKET_WATTS', rating)
  with pytest.raises(guard.PowerFault, match='rating'):
    guard.socket_rating()


@pytest.mark.parametrize('watts', [150, 180])
def test_saturated_socket_veto_before_device_probe(monkeypatch, watts):
  monkeypatch.setenv('CARROT_SOCKET_WATTS', str(watts))
  monkeypatch.setattr(guard, 'socket_sample', lambda rated: guard.MeterReading(time.monotonic_ns(), 12500, 8000 if rated == 150 else 9680))
  stub = SimpleNamespace(get_usbgpu_device=pytest.fail, get_usbgpu_power_status=pytest.fail, is_current_usbgpu_firmware=pytest.fail)
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', stub)
  with pytest.raises(guard.PowerFault, match='socket startup'):
    guard.preflight()


@pytest.mark.parametrize('change', [
  {'sample_ns': 1_000_000_001}, {'sample_ns': 950_000_000}, {'fault': 0}, {'fault': True},
  {'voltage_mv': 11899}, {'voltage_mv': 16001}, {'current_ma': 0}, {'current_ma': True},
  {'current_ma': 8750}, {'current_ma': 9999}, {'current_ma': 4000.0},
])
def test_socket_meter_bounds(tmp_path, change):
  path = tmp_path / 'meter.json'
  def read():
    return guard.socket_sample(150, path=path, clock=lambda: 1_000_000_000)
  with pytest.raises(guard.PowerFault):
    read()
  sample = {'voltage_mv': 12000, 'current_ma': 7750, 'fault': False, 'sample_ns': 950_000_001}
  path.write_text(json.dumps(sample))
  path.chmod(0o600)
  assert read().microwatts == 93_000_000
  for invalid in (json.dumps({**sample, **change}), 'null', '[]', json.dumps(sample) + ' ' * 512, '{'):
    path.write_text(invalid)
    with pytest.raises(guard.PowerFault):
      read()


@pytest.mark.parametrize('reason', ['temperature', 'memory', 'average', 'meter', 'bad_type', 'unavailable'])
def test_thermal_or_meter_trip_is_terminal(reason):
  now = [0.]
  def metrics():
    if now[0] and reason == 'unavailable':
      raise OSError
    hot = {'temperature': 90, 'bad_type': True}.get(reason, 69)
    return (hot, 90 if reason == 'memory' else 60, 91 if reason == 'average' else 63) if now[0] else (58, 67, 42)
  def meter(rated):
    assert rated == 180
    return guard.MeterReading(round((now[0]+1)*1e9), 14000, 9000 if now[0] and reason == 'meter' else 6800)
  monitor = guard.PowerGuard(90, lambda: (12000, 4000, False), lambda: 90, pytest.fail, lambda: now[0]+1,
                             metrics=metrics, rating=180, meter=meter)
  assert monitor.last['smu_avg_w'] == 42
  now[0] = 1.
  with pytest.raises(guard.PowerFault):
    monitor.check()
  assert monitor.last is None
  with pytest.raises(guard.PowerFault, match='latched'):
    monitor.check()


@pytest.mark.parametrize('warning', ['socket', 'memory', 'temperature'])
@pytest.mark.parametrize('readback', [True, False])
def test_meter_and_smu_derating(warning, readback):
  commands = [90]
  def create():
    return guard.PowerGuard(90, lambda: (12000, 5000, False), lambda: commands[-1] if readback else 90, commands.append,
                            metrics=lambda: (85 if warning == 'temperature' else 65, 86 if warning == 'memory' else 60, 63),
                            rating=150, meter=lambda _: guard.MeterReading(time.monotonic_ns(), 12500, 8000 if warning == 'socket' else 7200))
  if readback:
    assert create().last['ppt_w'] == 85
  else:
    with pytest.raises(guard.PowerFault, match='readback'):
      create()
  assert commands == [90, 85]


def test_smu_layout_and_truncated_table():
  class Fields(ctypes.Structure):
    _fields_ = [('AvgTemperature', ctypes.c_uint16 * 4), ('AverageSocketPower', ctypes.c_uint16)]
  class Layout(ctypes.Structure):
    _fields_ = [('SmuMetrics', Fields)]
  mod = SimpleNamespace(PPSMC_MSG_TransferTableSmu2Dram=17, TABLE_SMU_METRICS=19,
                        TEMP_HOTSPOT=1, TEMP_MEM=3, SmuMetricsExternal_t=Layout)
  calls = []
  wire = bytes(Layout(Fields((0, 65, 0, 62), 72)))
  def view(addr, size):
    assert addr == 888 and size == ctypes.sizeof(Layout)
    return wire
  smu = SimpleNamespace(smu_mod=mod, _send_msg=lambda cmd, arg, timeout: calls.append((cmd, arg, timeout)),
                        adev=SimpleNamespace(vram=SimpleNamespace(view=view)), driver_table_paddr=888)
  assert guard.smu_metrics(smu) == (65, 62, 72)
  assert calls == [(17, 19, 10)]
  wire = wire[:-1]
  with pytest.raises(guard.PowerFault, match='incomplete'):
    guard.smu_metrics(smu)


def test_meter_must_still_be_fresh_after_driver_readback():
  now = [1.]
  def metrics():
    if now[0] > 1.:
      now[0] += .003
    return 65, 66, 59
  def meter(_):
    return guard.MeterReading(round(now[0]*1e9) - 48_000_000, 12000, 7200)
  monitor = guard.PowerGuard(90, lambda: (12000, 5000, False), lambda: 90, pytest.fail,
                             clock=lambda: now[0], metrics=metrics, rating=150, meter=meter)
  now[0] = 2.
  with pytest.raises(guard.PowerFault, match='stale'):
    monitor.check()
  assert monitor.tripped and monitor.last is None


@pytest.mark.parametrize('stamp', [989_999_999, 990_000_000])
def test_meter_rejects_backward_or_changed_duplicate_samples(stamp):
  initial = guard.MeterReading(990_000_000, 12000, 6000)
  samples = iter((initial, initial, guard.MeterReading(stamp, 12000, 6100)))
  monitor = guard.PowerGuard(90, lambda: (12000, 5000, False), lambda: 90, pytest.fail,
                             clock=lambda: 1., rating=150, meter=lambda _: next(samples))
  monitor.check()
  with pytest.raises(guard.PowerFault, match='sequence'):
    monitor.check()
  assert monitor.tripped and monitor.last is None


def test_duplicate_meter_field_is_never_accepted(tmp_path):
  path = tmp_path / 'meter.json'
  path.write_text('{"sample_ns":1,"voltage_mv":11000,"voltage_mv":13000,"current_ma":7000,"fault":false}')
  path.chmod(0o600)
  with pytest.raises(guard.PowerFault, match='ambiguous'):
    guard.socket_sample(150, path=path, clock=lambda: 2)


@pytest.mark.parametrize("rating,budget", [(120, 84), (150, 105), (180, 120)])
def test_direct_input_budget(rating, budget):
  assert guard.BOARD_CEILING_UW == 150_000_000
  assert guard.board_budget_uw(rating) == budget * 1_000_000
  ma = budget * 80
  assert guard.bridge_power_uw(12500, ma - 1, False, direct=rating) == 12500 * (ma - 1)
  with pytest.raises(guard.PowerFault):
    guard.bridge_power_uw(12500, ma, False, direct=rating)


@pytest.mark.parametrize("rating", [None, 0, 180.0, True, 240])
def test_unconfirmed_direct_input(rating):
  with pytest.raises(guard.PowerFault):
    guard.board_budget_uw(rating)


def test_direct_watchdog_reserve(monkeypatch, tmp_path):
  monkeypatch.setattr(guard, "TRIP", tmp_path / "trip")
  guard.BridgeWatchdog(lambda: (12500, 9199, False), 180, clock=lambda: 1)
  with pytest.raises(guard.PowerFault, match="headroom"):
    guard.BridgeWatchdog(lambda: (12500, 9200, False), 180, clock=lambda: 1)


def test_guarded_worker_ppt_is_separate_from_board_budget(monkeypatch):
  monkeypatch.setattr(guard, "preflight", lambda: None)
  monkeypatch.setattr(guard.policy, "C4", True)
  monkeypatch.setattr(guard, "STANDARD_ONLY", False)
  monkeypatch.setattr(guard.policy, "direct_rating", lambda: 180)
  monkeypatch.setattr(guard, "TRIP", SimpleNamespace(exists=lambda: False))
  monkeypatch.delenv("AM_PERF_LEVEL", raising=False)
  monkeypatch.setenv("AM_POWER_LIMIT", "150")
  with pytest.raises(guard.PowerFault):
    guard.configure_guarded_load()
  monkeypatch.delenv("AM_POWER_LIMIT")
  assert guard.configure_guarded_load() == 100
  assert guard.os.environ["AM_POWER_LIMIT"] == "100"
  monkeypatch.setattr(guard.policy, "direct_rating", lambda: None)
  with pytest.raises(guard.PowerFault):
    guard.configure_guarded_load()


@pytest.mark.parametrize('diagnostic', ['available', 'missing', 'throws'])
def test_late_snapshot_latches_before_diagnostics(tmp_path, monkeypatch, diagnostic):
  marker = tmp_path / 'trip'
  monkeypatch.setattr(guard, 'TRIP', marker)
  times = iter((1., 1.006))
  calls, logs = [], []

  def snapshot_times():
    calls.append(marker.read_bytes())
    if diagnostic == 'throws':
      raise OSError('unavailable')
    return 1_000_020_000, 1_005_950_000, 1_005_960_000

  real_write = guard.os.write
  monkeypatch.setattr(guard.os, 'write', lambda fd, data: logs.append(data) if fd == 2 else real_write(fd, data))
  with pytest.raises(guard.PowerFault, match='late snapshot check'):
    guard.PowerGuard(100, lambda: (12500, 2200, False), lambda: 100, pytest.fail, clock=lambda: next(times),
                     direct=guard.Supply.STOCK, snapshot=True, snapshot_times=None if diagnostic == 'missing' else snapshot_times)
  assert marker.read_bytes().endswith(b':late snapshot')
  assert calls == ([] if diagnostic == 'missing' else [marker.read_bytes()])
  if diagnostic == 'available':
    assert b'before_us=20 events_us=5930 read_us=10 after_us=40' in logs[0]


def test_late_check_preserves_first_latch_and_reports_stage_times(tmp_path, monkeypatch):
  marker = tmp_path / 'trip'
  monkeypatch.setattr(guard, 'TRIP', marker)
  clock = iter((1., 1.001, 1.036))
  stages = iter((0, 25000000, 26000000, 35000000))
  monkeypatch.setattr(guard.time, 'monotonic_ns', lambda: next(stages))
  with pytest.raises(guard.PowerFault, match='total_us=36000 sample_us=1000 smu_us=25000 derate_us=0 ppt_us=9000'):
    guard.PowerGuard(100, lambda: (12500, 2200, False), lambda: 100, pytest.fail, clock=lambda: next(clock),
                     direct=guard.Supply.STOCK, snapshot=True, metrics=lambda: (60, 55, 72))
  assert marker.read_bytes().endswith(b':late check')
  guard.latch_trip(guard.PowerFault('supply fault'))
  assert marker.read_bytes().endswith(b':late check')


@pytest.mark.parametrize('car_name,flags,cutoff', [('TOYOTA_RAV4_TSS2', 1305, 11000), ('TOYOTA_RAV4_TSS2', 1304, 11400), ('TOYOTA_COROLLA_TSS2', 1305, 11400)])
def test_only_the_rav4_hybrid_has_the_lowest_cutoff(monkeypatch, car_name, flags, cutoff):
  from openpilot.cereal import car
  raw = car.CarParams.new_message(brand='toyota', carFingerprint=car_name, flags=flags).to_bytes()
  params = SimpleNamespace(Params=lambda: SimpleNamespace(get=lambda key: raw))
  monkeypatch.setitem(sys.modules, 'openpilot.common.params', params)
  guard.min_mv.cache_clear()
  try:
    assert guard.min_mv() == cutoff
    assert guard.panda_min_mv() == (10500 if cutoff == 11000 else cutoff)
    # The native watchdog has to accept every cutoff, or the eGPU does not start
    source = Path(guard.__file__).with_name('chestnut_watch.c').read_text(encoding='utf-8')
    assert f'minimum_mv < {guard.RAV4_HYBRID_MIN_MV} ' in source
  finally:
    guard.min_mv.cache_clear()


@pytest.mark.parametrize('brand,cutoff', [('toyota', 11400), ('hyundai', 11900), ('', 11900), (None, 11900), (b'damaged', 11900)])
def test_only_toyota_has_the_lower_cutoff(monkeypatch, brand, cutoff):
  from openpilot.cereal import car
  raw = brand if type(brand) is bytes or brand is None else car.CarParams.new_message(brand=brand).to_bytes()
  # Not every check has the compiled params
  params = SimpleNamespace(Params=lambda: SimpleNamespace(get=lambda key: raw if key == 'CarParamsPersistent' else None))
  monkeypatch.setitem(sys.modules, 'openpilot.common.params', params)
  guard.min_mv.cache_clear()
  try:
    assert guard.min_mv() == cutoff
    assert guard.bridge_power_uw(cutoff, 1000, False)
    with pytest.raises(guard.PowerFault):
      guard.bridge_power_uw(cutoff - 1, 1000, False)
    # Less voltage must not allow more current
    with pytest.raises(guard.PowerFault):
      guard.bridge_power_uw(cutoff, guard.board_budget_uw(150) // 12000, False, direct=150)
  finally:
    guard.min_mv.cache_clear()
