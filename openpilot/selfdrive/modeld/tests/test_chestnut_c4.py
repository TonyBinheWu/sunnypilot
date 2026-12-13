"""Offline C4 transport, direct-supply consent and worker regressions. No hardware required."""
import io
from contextlib import nullcontext
import mmap
import os
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.common import chestnut_usb as usb, device_inference as policy, sunny_models as sunny
from openpilot.selfdrive.alpamayo import inference, install, runtime
from openpilot.selfdrive.modeld import egpu_power, egpu_power_guard as guard, sunny_runner, sunny_worker


@pytest.fixture
def c4(monkeypatch, tmp_path):
  monkeypatch.setattr(policy, 'C4', True)
  monkeypatch.setattr(policy, 'PROFILE', tmp_path/'power'/'direct')
  monkeypatch.setattr(guard, 'TRIP', tmp_path/'trip')
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path/'models'))
  monkeypatch.delenv('AM_POWER_LIMIT', raising=False)
  sunny._lat2v_session_ready.cache_clear()
  yield
  sunny._lat2v_session_ready.cache_clear()


def bridge(root, speed, node='4-1.2', product='custom ed4e39b7-CLEAN'):
  path = root/node
  path.mkdir(exist_ok=True)
  for key, value in dict(speed=speed, busnum=4, devnum=17, idVendor='3801', idProduct='0001', product=product).items():
    (path/key).write_text(str(value))


@pytest.mark.parametrize('root,hub,endpoint,state', [
  (10000, 10000, 10000, 'ready'), (10000, 5000, 5000, 'hub_5g'), (5000, 5000, 5000, 'root_5g'),
  (10000, 10000, 5000, 'link_5g'), (5000, 5000, 10000, 'inconsistent'), (10000, 10000, 480, 'slow'),
])
def test_actual_enumeration(tmp_path, root, hub, endpoint, state):
  assert usb.link_report(tmp_path)['state'] == 'absent'
  bridge(tmp_path, endpoint)
  for name, rate in [('usb4', root), ('4-1', hub)]:
    (tmp_path/name).mkdir()
    (tmp_path/name/'speed').write_text(str(rate))
  report = usb.link_report(tmp_path)
  assert (report['root_mbps'], report['hub_mbps'], report['bridge_mbps'], report['state']) == (root, [hub], endpoint, state)
  bridge(tmp_path, 10000, '4-2')
  assert usb.link_report(tmp_path)['state'] == 'multiple'


@pytest.mark.parametrize('field,wrong', [('bus', 3), ('address', 19), ('speed', 3), ('product', 'AS2462'), ('custom', False)])
@pytest.mark.parametrize('product', ['custom ed4e39b7-CLEAN', 'custom 8516b768-CLEAN'])
def test_real_pinned_usb_product_without_is_custom_and_reenumeration(tmp_path, field, wrong, product):
  bridge(tmp_path, 10000, product=product)
  device = SimpleNamespace(handle=123, product=product)
  native = dict(bus=4, address=17, speed=5)
  lib = SimpleNamespace(libusb_get_device=lambda handle: handle, libusb_get_bus_number=lambda _: native['bus'],
                        libusb_get_device_address=lambda _: native['address'], libusb_get_device_speed=lambda _: native['speed'],
                        LIBUSB_SPEED_SUPER=4)
  assert usb.verified_handle(device, lib, tmp_path)
  if field == 'product':
    device.product = wrong
  elif field == 'custom':
    device.is_custom = wrong
  else:
    native[field] = wrong
  assert not usb.verified_handle(device, lib, tmp_path)


@pytest.mark.skipif(os.name != 'posix', reason='C4 file ownership and no-follow flags')
def test_socket_setting_requires_offroad_twice_and_rejects_symlinks(c4):
  flags = {'IsOffroad'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  for bad in [True, 200, 180., -1]:
    with pytest.raises(ValueError):
      policy.save_direct_rating(params, bad)
  policy.save_direct_rating(params, 150)
  assert policy.direct_rating() == 150
  for flag in ['IsOnroad', 'ForceOffroad', 'IsEngaged', 'UsbGpuActive', 'UsbGpuLoading']:
    flags.add(flag)
    with pytest.raises(ValueError):
      policy.save_direct_rating(params, 180)
    flags.remove(flag)
  assert policy.direct_rating() == 150
  policy.save_direct_rating(params, 0)
  assert policy.direct_rating() is None
  path = policy.PROFILE
  other = path.with_name('other')
  other.write_text('180\n')
  path.unlink()
  path.symlink_to(other)
  assert policy.direct_rating() is None


@pytest.mark.parametrize('watts,ppt', [(None, 0), (120, 74), (150, 95), (180, 100)])
def test_rating_policy_and_lat2v_to_etcw_fallback(c4, monkeypatch, watts, ppt):
  monkeypatch.setattr(policy, 'direct_rating', lambda: watts)
  monkeypatch.setattr(install, 'ready', lambda: True)
  monkeypatch.setattr(sunny, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(sunny, 'etcw_cached', lambda: True)
  monkeypatch.setenv('AM_POWER_LIMIT', '144')
  monkeypatch.setenv('CARROT_SOCKET_WATTS', '180')
  sunny.queue_lat2v()
  sunny.freeze_boot()
  sunny.choose_drive_fallback()
  assert guard.power_limit() == ppt and install.accessory_ready() == (ppt == 100)
  assert sunny.key_for(True) == sunny.LAT2V
  assert sunny.internal_primary(True) == (ppt == 0)
  assert sunny.key_for(True, True) == (sunny.ETCW if ppt in (74, 95) else sunny.LAT2V)
  config = {'inference': {'power_limit_w': 100}}
  if ppt == 100:
    runtime.check_accessory_profile(config)
  else:
    with pytest.raises(guard.PowerFault):
      runtime.check_accessory_profile(config)
  if ppt:
    assert egpu_power.chestnut_power_env() == {'AM_POWER_LIMIT': str(ppt), 'AM_PERF_LEVEL': 'auto'}
  else:
    with pytest.raises(guard.PowerFault):
      egpu_power.chestnut_power_env()
  guard.latch_trip()
  assert guard.power_limit() == 0 and not install.accessory_ready() and sunny.internal_primary(True)


@pytest.mark.parametrize('speed,ma,fault,ok', [(10000, 4000, False, True), (5000, 4000, False, True),
                                              (480, 4000, False, False), (10000, 0, False, False),
                                              (10000, 9900, False, False), (10000, 4000, True, False)])
def test_direct_12v_preflight(c4, monkeypatch, tmp_path, speed, ma, fault, ok):
  bridge(tmp_path, speed)
  monkeypatch.setattr(policy, 'direct_rating', lambda: 180)
  monkeypatch.setattr(usb, 'get_usbgpu_device', lambda: usb.get_usbgpu_devices(tmp_path)[0])
  monkeypatch.setattr(usb, 'get_usbgpu_power_status', lambda timeout_ms: usb.UsbGpuPowerStatus(12800, ma, fault))
  monkeypatch.setattr(guard, 'socket_sample', pytest.fail)
  if ok:
    assert egpu_power.configure_chestnut_power() == 100
  else:
    with pytest.raises(guard.PowerFault):
      egpu_power.configure_chestnut_power()


@pytest.mark.parametrize('reason', ['late', 'missing', 'low', 'budget', 'gap', 'fault', 'unplug'])
def test_continuous_load_watchdog_latches_on_failure(c4, monkeypatch, reason):
  clock = [0.]
  def sample():
    if clock[0]:
      if reason == 'late':
        clock[0] += .006
      if reason == 'unplug':
        raise OSError('unplugged')
      return 11899 if reason == 'low' else 12000, {'missing': 0, 'budget': 10500}.get(reason, 5400), reason == 'fault'
    return 12000, 4000, False
  monitor = guard.BridgeWatchdog(sample, 180, lambda: clock[0])
  assert monitor.latest()[0] == 12000
  monkeypatch.setattr(guard, 'time', SimpleNamespace(sleep=lambda _: clock.__setitem__(0, .06 if reason == 'gap' else .02)))
  def exit_worker(code):
    raise SystemExit(code)
  monkeypatch.setattr(guard.os, '_exit', exit_worker)
  with pytest.raises(SystemExit) as stop:
    monitor.run()
  assert stop.value.code == 78 and guard.TRIP.exists()
  detail = guard.TRIP.read_text()
  assert 0 < len(detail) <= 240
  assert ('OSError' if reason == 'unplug' else 'Chestnut interlock') in detail
  with pytest.raises(guard.PowerFault):
    monitor.latest()


def test_panda_veto_clears_queued_plan_eligibility(c4):
  class Bus(dict):
    pass
  sm = Bus(peripheralState=SimpleNamespace(voltage=12400, pandaType='tres'))
  sm.valid, sm.logMonoTime = {'peripheralState': True}, {'peripheralState': 555}
  assert guard.lat2v_power_ok(sm, 600)
  sm['peripheralState'].voltage = 11899
  assert not guard.lat2v_power_ok(sm, 601)
  sm['peripheralState'].voltage = 12400
  assert not guard.lat2v_power_ok(sm, 602)


def test_derated_lat2v_never_publishes(c4):
  limit = [100]
  guard_ = guard.PowerGuard(100, lambda: (12000, 4000, False), lambda: limit[-1], limit.append,
                            metrics=lambda: (86, 66, 70), direct=180)
  adapter = SimpleNamespace(chestnut_guard=guard_, runtime=SimpleNamespace(lock=threading.Lock()))
  with pytest.raises(guard.PowerFault, match='derated'):
    runtime.check_adapter_power(adapter)
  assert guard.TRIP.exists() and limit == [100, 85]


@pytest.mark.parametrize('size', [1, 7, 8, 9, 16, 17, 101])
def test_fp8_stream_bytes_and_fences(size):
  data = bytes(range(size))
  pending, actual, addresses = [], bytearray(), set()
  def copy(offset, buf):
    assert not pending and offset == len(actual)
    pending.append(buf)
    addresses.add(id(buf.obj))
  def fence():
    actual.extend(pending.pop())
  inference._stream_weights(io.BytesIO(data), size, copy, fence, 8)
  assert actual == data and not pending and len(addresses) <= 2
  for altered in (data[:-1], data + b'x'):
    with pytest.raises(ValueError, match='size differs'):
      inference._stream_weights(io.BytesIO(altered), size, lambda *_: None, lambda: None, 8)


def test_etcw_direct_host_packet_is_alias_safe_and_preserves_both_frames():
  w, h = 1344, 760
  stride, rows, uv, size = sunny_runner.get_nv12_info(w, h)
  n = stride * (rows + uv)
  old = np.zeros(128 + 2*n, np.uint8)
  adapter = SimpleNamespace(is_native=True, chestnut=True, split=[], packed_input=old,
                            frames=old[128:].reshape(2, n), _vision_input_names=['img', 'big_img'],
                            _road_key='img', _wide_key='big_img', numpy_inputs={'tfm': old[:72].view(np.float32)})
  model = object.__new__(sunny_runner.SunnyModelState)
  model.image_owner = model.image_file = None
  model.usbgpu, model.key, model.dims = True, sunny.ETCW, (w, h)
  model.stride, model.uv_offset, model.size = stride, rows * stride, size
  model.shared = mmap.mmap(-1, size * 2)
  class Host:
    def __init__(self, packet, device):
      assert device == 'NPY'
      self.packet = packet
    def _buffer(self):
      return self
    def as_memoryview(self, allow_zero_copy):
      assert allow_zero_copy
      return memoryview(self.packet)
  assert sunny_worker.bind_packed_frames(adapter, model.shared, n, lambda a, device: Host(a.copy(), device)) is None
  assert adapter.packed_input is old
  offset = sunny_worker.bind_packed_frames(adapter, model.shared, n, Host)
  assert offset == 128
  spec = dict(camera_bytes=n, views=[], packed_offset=offset)
  model._accept_layout(spec)
  for k in (1, 3, 5):
    adapter.numpy_inputs['tfm'][:] = k
    model.stage({name: SimpleNamespace(width=w, height=h, stride=stride, uv_offset=rows * stride,
                                       data=bytes([k+i])*size) for i, name in enumerate(('img', 'big_img'))})
    assert np.all(adapter.host.packet[:72].view(np.float32) == k)
    assert np.all(adapter.frames[0] == k) and np.all(adapter.frames[1] == k+1)
  assert not np.any(old)
  for invalid in [True, -1, 1<<24]:
    with pytest.raises(ValueError):
      model._accept_layout(dict(spec, packed_offset=invalid))
  model.image_file = object()
  with pytest.raises(ValueError):
    model._accept_layout(spec)
  adapter.split = ['frame']
  assert sunny_worker.bind_packed_frames(adapter, model.shared, n, pytest.fail) is None
  model.image_file = None
  del adapter
  model.shared.close()


@pytest.mark.parametrize("length", [4, 12, 16, 20, 28, 32, 36, 92])
def test_etcw_amd_upload_covers_each_byte_once(monkeypatch, length):
  import sys
  from openpilot.sunnypilot.modeld_v2.helpers import _upload
  sent = []
  class Buffer:
    def __init__(self, device, size, opaque=None):
      self.device, self.size, self.data = device, size, opaque
    def view(self, size, start):
      assert start + size <= self.size
      view = Buffer(self.device, size, self.data[start:start + size] if self.data is not None else None)
      view.start = start
      return view
    def ensure_allocated(self):
      return self
    def copy_from(self, source):
      assert source.size == self.size and source.start == self.start == len(sent)
      sent.extend(source.data)
  monkeypatch.setitem(sys.modules, 'tinygrad.device', SimpleNamespace(Buffer=Buffer))
  payload = bytes(range(length))
  _upload(Buffer('AMD', length), memoryview(payload), chunk=16)
  assert bytes(sent) == payload


@pytest.mark.parametrize('cached,watts,lat2v,attempts', [
  (False, 150, False, ['etcw']), (False, 180, True, ['etcw', 'lat2v']),
  (True, 180, True, ['lat2v']), (False, None, False, []),
])
def test_installer_order_and_etcw_mirror_failure(c4, monkeypatch, cached, watts, lat2v, attempts):
  import sys
  from contextlib import nullcontext
  from openpilot.selfdrive.modeld import lat2v_installer as installer
  params = SimpleNamespace(get_bool=lambda name: name == 'IsOffroad')
  monkeypatch.setitem(sys.modules, 'openpilot.common.params', SimpleNamespace(Params=lambda: params))
  seen = []
  monkeypatch.setattr(policy, 'direct_rating', lambda: watts)
  monkeypatch.setattr(sunny, 'internal_primary', lambda: False)
  monkeypatch.setattr(sunny, 'key_for', lambda _: sunny.LAT2V)
  monkeypatch.setattr(sunny, 'lat2v_request', lambda: {'id': 'queued'})
  monkeypatch.setattr(sunny, 'installer_lock', lambda blocking: nullcontext())
  monkeypatch.setattr(sunny, 'etcw_prepare_needed', lambda: not cached)
  def prepare(*args):
    seen.append('etcw')
    if lat2v:
      raise OSError('unavailable mirror')
    raise ValueError('stop')
  monkeypatch.setattr(sunny, 'prepare_catalog_model', prepare)
  monkeypatch.setattr(installer, 'prepare_once', lambda *_: seen.append('lat2v'))
  monkeypatch.setattr(installer, 'time', SimpleNamespace(monotonic=lambda: 1., sleep=lambda _: (_ for _ in ()).throw(InterruptedError())))
  if watts == 150:
    with pytest.raises(InterruptedError):
      installer.main()
  else:
    installer.main()
  assert seen == attempts


@pytest.mark.parametrize('case', ['ok', 'rating', 'profile', 'supply', 'vram'])
def test_selected_runtime_claims_owner_and_checks_power_before_upload(c4, monkeypatch, tmp_path, case):
  import sys
  from openpilot.selfdrive.alpamayo import selected
  from openpilot.selfdrive.modeld import precompiled_worker
  order = []
  board = SimpleNamespace(arch='gfx1200', renderer=SimpleNamespace(target='USB+AMD:LLVM:gfx1200'),
                          iface=SimpleNamespace(dev_impl=SimpleNamespace(vram_size=(4096 if case == 'vram' else 8176) << 20)))
  class Backend:
    DEFAULT = 'AMD'
    def __getitem__(self, key):
      assert key == self.DEFAULT
      order.append('open')
      return board
  def preflight():
    order.append('supply')
    if case == 'supply':
      raise guard.PowerFault('missing measurements')
  def attach(device, watts):
    assert device is board and watts == 100
    order.append('attach')
    return object()
  monkeypatch.setenv('AM_POWER_LIMIT', '144' if case == 'profile' else '100')
  monkeypatch.setenv('AM_PERF_LEVEL', 'auto')
  monkeypatch.setenv('DEV', 'USB+AMD:LLVM')
  monkeypatch.setenv('XDG_CACHE_HOME', str(tmp_path))
  monkeypatch.setattr(policy, 'direct_rating', lambda: 150 if case == 'rating' else 180)
  monkeypatch.setattr(inference, 'verify_checkout', lambda *_: order.append('runtime'))
  monkeypatch.setattr(inference, 'verify_nvidia_source', lambda: order.append('source'))
  monkeypatch.setattr(selected.runtime, 'require_firmware', lambda _: order.append('firmware'))
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda: order.append('owner'))
  monkeypatch.setattr(guard, 'preflight', preflight)
  monkeypatch.setattr(guard, 'attach', attach)
  monkeypatch.setattr(selected, 'weights', SimpleNamespace(HASH_MULTIPLIER=7), raising=False)
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(__file__=str(tmp_path/'tinygrad/__init__.py'), Device=Backend()))
  if case == 'ok':
    inference.verify_runtime()
    assert order == ['runtime', 'source', 'firmware', 'owner', 'supply', 'open', 'attach']
    assert board.carrot_power_guard and selected.weights._upload_bulk is inference._upload_weights
  else:
    with pytest.raises((guard.PowerFault, ValueError)):
      inference.verify_runtime()
    assert 'attach' not in order and ('open' in order) == (case == 'vram')
    assert not hasattr(selected.weights, '_upload_bulk')


@pytest.mark.parametrize('product', ['custom 8516b768-DIRTY', 'custom 8516b769-CLEAN', '', 'custom 8516b768-CLEAN x'])
def test_unknown_chestnut_builds_remain_blocked(tmp_path, product):
  bridge(tmp_path, 5000, product=product)
  assert usb.link_report(tmp_path)['state'] == 'firmware'


def test_c4_direct_gen1_link_with_new_firmware(tmp_path):
  bridge(tmp_path, 5000, node='4-1', product='custom 8516b768-CLEAN')
  (tmp_path/'usb4').mkdir()
  (tmp_path/'usb4'/'speed').write_text('5000')
  assert usb.link_report(tmp_path)['state'] == 'root_5g'


def test_watchdog_preserves_first_reason_and_exits_on_write_failure(c4, monkeypatch, tmp_path):
  def stop(code):
    raise SystemExit(code)
  monkeypatch.setattr(guard.os, '_exit', stop)
  for reason in ('first', 'second'):
    with pytest.raises(SystemExit) as exc:
      guard.trip(reason)
    assert exc.value.code == 78 and guard.TRIP.read_text() == 'first'
  monkeypatch.setattr(guard, 'TRIP', tmp_path/'missing'/'trip')
  with pytest.raises(SystemExit) as exc:
    guard.trip('sample')
  assert exc.value.code == 78


@pytest.mark.parametrize('connected,saved,text,limit', [
  (False, None, None, 0), (True, None, 180, 0), (True, 120, 120, 74), (True, 150, 150, 95), (True, 180, 180, 100),
])
def test_socket_prefill_preserves_confirmed_limits(c4, monkeypatch, connected, saved, text, limit):
  monkeypatch.setattr(policy, 'direct_rating', lambda: saved)
  assert policy.suggested_rating(connected) == text
  assert guard.power_limit() == limit

def test_native_chestnut_watchdog(tmp_path):
  import shutil
  import subprocess
  import sys
  from pathlib import Path

  if sys.platform != 'linux' or not shutil.which('gcc') or not Path('/usr/include/libusb-1.0/libusb.h').exists():
    pytest.skip('Linux gcc and libusb headers required')
  here = Path(__file__).parent
  fake = tmp_path/'fake'
  subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', '-Werror', here.parent/'chestnut_sample.c',
                  here/'chestnut_mock.c', '-pthread', '-Wl,--wrap=libusb_control_transfer', '-o', fake], check=True)
  for mode, reason in enumerate(('', 'USB status (-4)', 'sample us', 'mV (11899)', 'board mW (121000)',
                                 'mA (0)', 'supply fault', 'USB status (2)', '', 'mV (11899)', 'USB status (-7)', 'poll clock', 'USB status (-4)', '')):
    trip = tmp_path/f'trip-{mode}'
    proc = subprocess.run([fake, str(mode), trip, tmp_path/'bus'], timeout=3)
    assert proc.returncode == (78 if reason else 0)
    if reason:
      assert reason in trip.read_text()
    else:
      assert not trip.exists()


@pytest.mark.parametrize('link,free_mb,block', [
  (5000, 1024, 508 << 10), (10000, 511, 4 << 20), (10000, 512, 8 << 20),
])
def test_fp8_link_frame_size_and_tail(c4, monkeypatch, link, free_mb, block):
  ticks = [0.]
  monkeypatch.setattr(inference, 'time', SimpleNamespace(monotonic=lambda: ticks[0]))
  monkeypatch.setattr(inference, 'os', SimpleNamespace(sysconf=lambda k: 4096 if k == 'SC_PAGE_SIZE' else free_mb * 256))
  pending, samples, copies, buffers = [], [], [], set()
  data = b'a' * block + b'b' * block + b'c' * 16
  def submit(offset, view):
    assert not pending
    buffers.add(id(view.obj))
    pending.append((offset, view))
  def sync():
    offset, view = pending.pop()
    assert view == data[offset:offset+len(view)]
    copies.append((offset, len(view)))
    ticks[0] += .012
  def check():
    assert not pending
    samples.append(len(copies))
  monitor = SimpleNamespace(link_mbps=link, cap=100, check=check, transfer_slot=nullcontext)
  inference._guarded_upload(io.BytesIO(data), len(data), submit, sync, monitor)
  assert buffers and len(buffers) == 2
  assert copies == [(0, block), (block, block), (2*block, 16)]
  assert samples == [0, 2, 3]
  assert monitor.upload_mbps == round(len(data)*8/.036/1e6, 1)


@pytest.mark.parametrize('failure', ['usb', 'derate', 'short', 'link'])
def test_guarded_fp8_transfer_never_replays_a_failed_chunk(c4, monkeypatch, failure):
  ticks = [0.]
  monkeypatch.setattr(inference, 'time', SimpleNamespace(monotonic=lambda: ticks[0]))
  seen = []
  monitor = SimpleNamespace(link_mbps=480 if failure == 'link' else 5000, cap=100, check=lambda: None, transfer_slot=nullcontext)
  def sync():
    ticks[0] += .022
    if failure == 'usb':
      raise TimeoutError('USB -7')
    if failure == 'derate':
      monitor.cap = 85
  total = 2 * inference.GEN1_BLOCK
  data = bytes(total - int(failure == 'short'))
  expected = {'usb': TimeoutError, 'short': ValueError}.get(failure, guard.PowerFault)
  with pytest.raises(expected):
    inference._guarded_upload(io.BytesIO(data), total, lambda offset, view: seen.append(offset), sync, monitor)
  assert seen == ([] if failure == 'link' else [0])
  assert not hasattr(monitor, 'upload_mbps')
  assert guard.TRIP.exists() == (failure == 'derate')


def test_idle_refresh_uses_guard_and_preserves_active_checks(c4):
  clock = [0.]
  reads, samples = [], []
  def sample():
    samples.append(clock[0])
    return (12500, 5000, False)
  monitor = guard.PowerGuard(100, sample, lambda: reads.append(clock[0]) or 100, pytest.fail,
                             clock=lambda: clock[0], direct=180)
  clock[0] = .90
  monitor.refresh_between_frames()
  assert reads == [0.]
  clock[0] = .95
  monitor.refresh_between_frames()
  clock[0] = 1.001
  monitor.check()
  assert reads == [0., .95] and samples == [0., .95, 1.001]
  clock[0] = 1.96
  monitor.check()
  assert reads[-1] == 1.96
  monitor.read_cap = lambda: 144
  clock[0] = 2.92
  with pytest.raises(guard.PowerFault, match='readback'):
    monitor.refresh_between_frames()
  assert guard.TRIP.exists()


def test_reset_fences_before_ready_and_reports_amd_fault():
  order = []
  engine = SimpleNamespace(reset=lambda: order.append('reset'),
                           power_guard=SimpleNamespace(check=lambda: order.append('guard')))
  gpu = SimpleNamespace(synchronize=lambda: order.append('fence'),
                        error_state=SimpleNamespace(host=SimpleNamespace(view=lambda fmt: [1])))
  with pytest.raises(RuntimeError, match='reset'):
    sunny_worker.reset_engine(engine, gpu)
  assert order == ['reset', 'fence', 'guard']
  sunny_worker.reset_engine(engine, None)
  assert order[-1] == 'reset'


@pytest.mark.parametrize('fresh', [(False,), (True, False), (True, True)])
def test_powered_park_saves_only_with_two_fresh_checks(c4, monkeypatch, fresh):
  from openpilot.selfdrive.alpamayo import carrot
  flags = {'IsOffroad', 'ForceOffroad', 'ForceOffroadActive', 'ForceOffroadObserver'}
  params = SimpleNamespace(get_bool=flags.__contains__)
  checks = []
  def verify(p, mode):
    assert p is params and mode == 'powered_park'
    checks.append(mode)
    return fresh[len(checks)-1]
  monkeypatch.setattr(carrot, 'strictly_parked', verify)
  if all(fresh):
    policy.save_direct_rating(params, 180)
    assert policy.PROFILE.read_bytes() == b'180\n'
  else:
    with pytest.raises(ValueError):
      policy.save_direct_rating(params, 180)
    assert not policy.PROFILE.exists()
  assert len(checks) == len(fresh)


def test_native_copy_slot_releases_on_error_and_fails_closed(c4):
  released = []
  monitor = object.__new__(guard.NativeMonitor)
  monitor.lib = SimpleNamespace(chestnut_begin_copy=lambda: 0, chestnut_end_copy=lambda: released.append(True))
  with pytest.raises(TimeoutError), monitor.transfer_slot():
    raise TimeoutError
  assert released == [True]
  monitor.lib.chestnut_begin_copy = lambda: -1
  with pytest.raises(guard.PowerFault), monitor.transfer_slot():
    pytest.fail('no copy while telemetry is overdue')
  assert guard.TRIP.exists() and released == [True]
