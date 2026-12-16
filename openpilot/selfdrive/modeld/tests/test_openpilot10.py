"""Runtime contract tests. Optional private fixtures are never executed by the test reader."""
import base64
import io
import os
from pathlib import Path
import pickle
import struct

import numpy as np
import pytest

from openpilot.common import openpilot10_models as packages, sunny_models as library
from openpilot.selfdrive.modeld import openpilot10 as op, sunny_worker
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info


@pytest.mark.parametrize('key', packages.MODELS)
def test_install_separate_device_artifacts(key, monkeypatch, tmp_path):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  files = []
  monkeypatch.setattr(library, 'download', lambda url, digest, dest, *args: files.append((url, digest, dest)))
  monkeypatch.setattr(library, 'install_runtime', lambda *args, official: files.append(official))
  big = packages.MODELS[key]['big']
  with pytest.raises(ValueError):
    library.prepare_catalog_model(big, key, lambda: False)
  with pytest.raises(ValueError):
    library.prepare_catalog_model(not big, key, lambda: True)
  assert files == []
  library.prepare_catalog_model(big, key, lambda: True)
  assert files[0] is True and len(files) == 4
  for url, digest, dest in files[1:3]:
    assert url == packages.PREFIX[False] + dest.name
    assert not dest.name.startswith('big_') and packages.WARPS[dest.name][0] == digest
    assert dest.parent != library.warp_directory()
  assert files[-1][2] == library.model_file(key)
  assert library.requires_camera_pair(key) and not library.requires_camera_pair(library.ETCW)


def test_springbok_preflight_before_driver_import(monkeypatch, tmp_path):
  from openpilot.selfdrive.modeld import egpu_power_guard as guard, precompiled_worker
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  key = packages.SPRINGBOK
  calls = []
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda: calls.append('owner'))

  def no_power():
    calls.append('preflight')
    raise guard.PowerFault('unpowered')

  monkeypatch.setattr(guard, 'configure_springbok_load', no_power)
  monkeypatch.setattr(library, 'digest', lambda p: 'bad')
  with pytest.raises(ValueError, match='Unverified'):
    sunny_worker.load_engine(key, 1344, 760)
  assert not calls
  monkeypatch.setattr(library, 'digest', lambda p: packages.WARPS[p.name][0] if p.name in packages.WARPS else packages.MODELS[key]['sha256'])
  with pytest.raises(guard.PowerFault, match='unpowered'):
    sunny_worker.load_engine(key, 1344, 760)
  assert calls == ['owner', 'preflight']


@pytest.mark.parametrize('count', [2580, 18452])
def test_decoder(count):
  raw = np.zeros((1, count), dtype=np.float32)
  raw[0, 2062:2066] = [1, 2, 3, 4]
  decoded = op.decode(op.Parser(), raw.copy(), count)
  assert decoded['plan'].shape == (1, 33, 15)
  np.testing.assert_array_equal(decoded['action'], [[1, 2, 3, 4]])
  for invalid in (raw.T, raw.astype(np.float64), raw[:, :-1]):
    with pytest.raises(ValueError):
      op.decode(op.Parser(), invalid, count)
  raw[0, -1] = np.nan
  with pytest.raises(ValueError):
    op.decode(op.Parser(), raw, count)


class Placeholder:
  def __new__(cls, *args, **kwargs):
    return object.__new__(cls)

  def __call__(self, *args, **kwargs):
    return self

  def __setstate__(self, state):
    pass

  def __setitem__(self, key, value):
    pass

  def append(self, value):
    pass


class Metadata(pickle.Unpickler):
  def find_class(self, module, name):
    return slice if (module, name) == ('builtins', 'slice') else Placeholder

  def persistent_load(self, key):
    length, offset = key
    assert length > 0 and offset >= 0 and offset % 256 == 0
    self.spans.append(offset + length)
    return Placeholder()


def verified_metadata(path, digest, size, *, packed=False):
  assert path.stat().st_size == size and library.digest(path) == digest
  with path.open('rb') as f:
    header = f.read(struct.unpack('<q', f.read(8))[0]) if packed else f.read()
  reader = Metadata(io.BytesIO(header))
  reader.spans = []
  result = reader.load()
  if packed:
    assert max(reader.spans) == size - 8 - len(header)
  return result


@pytest.mark.skipif(not os.getenv('OPENPILOT10_FIXTURES'), reason='requires pinned private exports')
@pytest.mark.parametrize('key', packages.MODELS)
def test_official_artifacts(key):
  root = Path(os.environ['OPENPILOT10_FIXTURES'])
  entry = packages.MODELS[key]
  big = entry['big']
  jit = verified_metadata(root / ('springbok.pkl' if big else 'scarab.pkl'), entry['sha256'], entry['size'], packed=True)
  slices = Metadata(io.BytesIO(base64.b64decode(jit['metadata']['metadata']['output_slices']))).load()
  start = 0
  for head, width in op.HEADS.items():
    assert slices[head] == slice(start, start + width)
    start += width
  assert slices['hidden_state'] == slice(start, start + (16384 if big else 512))
  for width, height in [(1344, 760), (1928, 1208)]:
    name = f'driving_warp_{width}x{height}_tinygrad.pkl'
    warp = verified_metadata(root / f'warp{width}.pkl', *packages.WARPS[name])
    stride, y, uv, _ = get_nv12_info(width, height)
    frame_size = stride * (y + uv)
    _, count = op.check_specs(jit, warp, big, frame_size)
    assert slices['pad'] == slice(count - 2, count)
    for wrong_device, size in [(not big, frame_size), (big, frame_size + 1)]:
      with pytest.raises(ValueError):
        op.check_specs(jit, warp, wrong_device, size)


@pytest.mark.skipif(not os.getenv('OPENPILOT10_FIXTURES'), reason='requires pinned runtime archive')
def test_official_runtime_install(tmp_path, monkeypatch):
  root = Path(os.environ['OPENPILOT10_FIXTURES'])
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  archive = root / 'tg.zip'
  assert library.digest(archive) == packages.RUNTIME_SHA
  response = io.BytesIO(archive.read_bytes())
  response.headers = {'Content-Length': str(archive.stat().st_size)}
  monkeypatch.setattr(library.urllib.request, 'urlopen', lambda *a, **kw: response)
  library.install_runtime(lambda: True, official=True)
  runtime = library.directory() / packages.RUNTIME
  assert (runtime / 'tinygrad/__init__.py').is_file() and (runtime / 'examples/openpilot/helpers.py').is_file()
  assert not library.runtime().exists()


def test_install_interrupted_selection_unchanged(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(library, 'install_runtime', lambda *args, **kwargs: None)
  monkeypatch.setattr(library, 'download', lambda *args: None)
  library.save('big', library.ETCW_FOVEATED)
  parked = iter([True, False])
  with pytest.raises(ValueError, match='interrupted'):
    library.select(True, packages.SPRINGBOK, lambda: next(parked))
  assert library.key_for(True) == library.ETCW_FOVEATED


def test_missing_loader_cannot_replace_existing_model_choice(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  library.save('big', library.ETCW_DUAL)
  broken = library.directory() / packages.RUNTIME / 'tinygrad'
  broken.mkdir(parents=True)
  (broken / '__init__.py').touch()
  with pytest.raises(ValueError, match='Incomplete'):
    library.select(True, packages.SPRINGBOK, lambda: True)
  assert library.key_for(True) == library.ETCW_DUAL


@pytest.mark.parametrize('fault', ['shape', 'dynamic', 'name', None])
def test_static_binding_rejects_changed_signature(monkeypatch, fault):
  import sys
  from types import SimpleNamespace
  from unittest.mock import Mock

  captured = Mock(expected_names=['img'], expected_input_info=['fixed'])
  prepare = Mock(return_value=(['buffer'], {'n': 1} if fault == 'dynamic' else {},
                              ['wrong' if fault == 'name' else 'img'], ['wrong' if fault == 'shape' else 'fixed']))
  monkeypatch.setitem(sys.modules, 'tinygrad.engine.jit', SimpleNamespace(_prepare_jit_inputs=prepare))
  jit = SimpleNamespace(captured=captured)
  if fault:
    with pytest.raises(ValueError, match='static JIT'):
      op.bind_static(jit, img=1)
    captured.assert_not_called()
  else:
    execute = op.bind_static(jit, img=1)
    execute()
    execute()
    assert captured.call_count == 2
    captured.assert_called_with(['buffer'], {})
  prepare.assert_called_once_with((), {'img': 1})


def test_scarab_dispatch_alternates_histories_and_rebinds_after_reset(monkeypatch):
  from types import SimpleNamespace
  from unittest.mock import Mock

  engine = object.__new__(op.Engine)
  engine.direct, engine.guard, engine.chestnut = True, None, False
  engine.host = np.zeros(packages.HOST_HEADER, np.uint8)
  engine.previous = np.zeros(8, np.float32)
  engine.numpy_inputs = dict(tfm=np.zeros((2, 3, 3)), desire=np.zeros(8), traffic_convention=np.zeros(2), action_t=np.zeros(2))
  engine.count, engine.parser = 2580, op.Parser()
  engine.inputs = {}
  engine.upload, engine.model = Mock(), Mock()
  engine.fixed_warp = Mock(return_value='image')
  engine.history, engine.outputs = {'q': Mock()}, {'next_q': Mock()}
  engine.read_buffer = SimpleNamespace(as_memoryview=lambda: bytearray(2580*4))
  a, b = engine.history['q'], engine.outputs['next_q']
  bindings, calls = [], []

  def bind(jit, new_img, output_buffers, q):
    out = output_buffers['next_q']
    bindings.append((q, out))
    return lambda: calls.append((q, out))

  monkeypatch.setattr(op, 'bind_static', bind)
  context = dict(desire_pulse=np.zeros(8), action_t=np.zeros(2), traffic_convention=np.array([1., 0.]))
  matrices = {'img': np.eye(3), 'big_img': np.eye(3)}
  engine.reset()
  for _ in range(5):
    engine.run({}, matrices, context)
  assert bindings == [(a, b), (b, a)]
  assert calls == bindings*2 + [(a, b)]
  engine.reset()
  engine.run({}, matrices, context)
  assert len(bindings) == 3 and calls[-1] == bindings[-1] == (b, a)
  assert engine.fixed_warp.call_count == engine.upload.call_count == 6


@pytest.mark.parametrize('gates,dispatched', [([True, False], 0), ([True, True, False], 1)])
def test_scarab_benchmark_aborts_on_lost_park(monkeypatch, gates, dispatched):
  from unittest.mock import Mock
  from tools.dual_track import bench_scarab
  runner = Mock()
  monkeypatch.setattr(bench_scarab, 'SunnyModelState', lambda *args: runner)
  with pytest.raises(RuntimeError, match='Parking state changed'):
    bench_scarab._run(1344, 760, 3, True, iter(gates).__next__)
  assert runner.run.call_count == dispatched
  runner.close.assert_called_once()


@pytest.fixture
def springbok_supply(tmp_path, monkeypatch):
  from types import SimpleNamespace
  from openpilot.common import chestnut_usb as usb
  from openpilot.selfdrive.modeld import egpu_power_guard as g
  monkeypatch.setattr(g.policy, 'C4', True)
  monkeypatch.setattr(g, 'STANDARD_ONLY', False)
  monkeypatch.setattr(g, 'TRIP', tmp_path/'trip')
  monkeypatch.setattr(g.policy, 'PROFILE', tmp_path/'profile')
  monkeypatch.setattr(g.policy, 'direct_rating', lambda: None)
  monkeypatch.delenv('AM_PERF_LEVEL', raising=False)
  monkeypatch.delenv('AM_POWER_LIMIT', raising=False)
  monkeypatch.setattr(usb, 'get_usbgpu_device', lambda: SimpleNamespace(speed_mbps=5000, product='custom'))
  monkeypatch.setattr(usb, 'is_current_usbgpu_firmware', lambda p: True)
  sample = SimpleNamespace(voltage_mv=12500, current_ma=2000, fault=False)
  monkeypatch.setattr(usb, 'get_usbgpu_power_status', lambda timeout_ms: sample)
  return g, sample


def test_springbok_stable_window_uses_distinct_samples(springbok_supply):
  g, _ = springbok_supply
  now = [0.]
  samples = iter((12100, 12600, 13000, 13500, 13510, 13400))
  g.wait_for_springbok_supply(lambda: next(samples), sleep=lambda delay: now.__setitem__(0, now[0]+delay), clock=lambda: now[0])
  assert now[0] == pytest.approx(.30)


def test_springbok_unstable_supply_has_bounded_wait(springbok_supply):
  g, _ = springbok_supply
  now = [0.]
  with pytest.raises(g.PowerFault, match='unstable supply'):
    g.wait_for_springbok_supply(lambda: 12399, sleep=lambda delay: now.__setitem__(0, now[0]+delay), clock=lambda: now[0])
  assert 1 <= now[0] < 1.06


def test_springbok_voltage_drop_during_preflight(springbok_supply, monkeypatch):
  from openpilot.common import chestnut_usb as usb
  g, sample = springbok_supply
  mv = iter((13650, 11866, 13300))

  def read(timeout_ms):
    sample.voltage_mv = next(mv)
    sample.current_ma = 4544
    return sample

  monkeypatch.setattr(usb, 'get_usbgpu_power_status', read)
  with pytest.raises(g.PowerFault, match='voltage outside'):
    g.configure_springbok_load()
  assert next(mv) == 13300
  assert 'AM_POWER_LIMIT' not in os.environ


def test_springbok_voltage_after_load_is_latched(springbok_supply):
  g, _ = springbok_supply
  mv = iter((13650, 13430, 11866, 13200))
  guard = g.PowerGuard(100, lambda: (next(mv), 4544, False), lambda: 100, pytest.fail, direct=g.Supply.STOCK)
  with pytest.raises(g.PowerFault, match='voltage outside'):
    g.check_springbok_warmup(guard)
  assert guard.tripped and g.TRIP.exists() and next(mv) == 13200
  g.save_trip_record()
  path = g.policy.PROFILE.parent/'last-trip.json'
  assert 'voltage outside' in path.read_text()
  assert g.TRIP.exists() and not g.policy.PROFILE.exists()
  g.TRIP.unlink()
  g.save_trip_record()
  assert path.exists() and not g.TRIP.exists()


@pytest.mark.parametrize('payload', [b'', b'bridge '+b'x'*510, b'unrelated', b'guard x\ny', b'bridge \xff'])
def test_springbok_bad_trip_record_is_ignored(springbok_supply, payload):
  g, _ = springbok_supply
  g.TRIP.write_bytes(payload)
  g.save_trip_record()
  assert not (g.policy.PROFILE.parent/'last-trip.json').exists()
  assert g.TRIP.read_bytes() == payload


def test_stock_springbok_only(springbok_supply):
  g, _ = springbok_supply
  assert g.configure_springbok_load() == (100, g.Supply.STOCK)
  assert os.environ['AM_POWER_LIMIT'] == '100'
  assert not g.policy.PROFILE.exists() and g.power_limit() == 0
  with pytest.raises(g.PowerFault):
    g.configure_guarded_load()
  monitor = g.PowerGuard(100, lambda: (12500, 3000, False), lambda: 100, pytest.fail, direct=g.Supply.STOCK)
  assert monitor.last['stock'] and 'direct_rating_w' not in monitor.last


@pytest.mark.parametrize('fault', ['trip', 'saved', 'low', 'reserve', 'bridge', 'perf', 'ppt', 'standard', 'missing'])
def test_springbok_preflight_refuses_invalid(springbok_supply, monkeypatch, fault):
  from openpilot.common import chestnut_usb as usb
  g, sample = springbok_supply
  if fault == 'trip':
    g.TRIP.touch()
  elif fault == 'saved':
    g.policy.PROFILE.write_bytes(b'0\n')
  elif fault == 'low':
    sample.voltage_mv = 11899
  elif fault == 'reserve':
    sample.current_ma = 8000
  elif fault == 'bridge':
    sample.fault = True
  elif fault == 'perf':
    monkeypatch.setenv('AM_PERF_LEVEL', 'high')
  elif fault == 'ppt':
    monkeypatch.setenv('AM_POWER_LIMIT', '150')
  elif fault == 'standard':
    monkeypatch.setattr(g.policy, 'C4', False)
  else:
    monkeypatch.setattr(usb, 'get_usbgpu_device', lambda: None)
  with pytest.raises(g.PowerFault):
    g.configure_springbok_load()


@pytest.mark.parametrize('direct,cap', [(120, 74), (150, 95), (180, 100)])
def test_springbok_preserves_saved_profile(springbok_supply, monkeypatch, direct, cap):
  g, _ = springbok_supply
  monkeypatch.setattr(g.policy, 'direct_rating', lambda: direct)
  assert g.configure_springbok_load() == (cap, direct)
  assert os.environ['AM_POWER_LIMIT'] == str(cap)


@pytest.mark.skipif(not Path('/proc/self/fd').is_dir(), reason='native C4 monitor')
def test_native_bridge_watchdog(tmp_path):
  import subprocess
  import sys
  source = Path(op.__file__).with_name('chestnut_watch.c')
  subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror', '-pthread', str(source), '-o', 'watch.so'],
                 check=True, cwd=tmp_path)
  # Real native monitor, fake transfer, private lock and latch per subprocess.
  script = """
import ctypes as c,sys,time,os
test=sys.argv[1]
lib=c.CDLL('./watch.so')
@c.CFUNCTYPE(c.c_int,c.c_void_p,c.c_uint8,c.c_uint8,c.c_uint16,c.c_uint16,c.POINTER(c.c_ubyte),c.c_uint16,c.c_uint)
def send(h,r,b,v,i,x,n,t):
 assert (h,r,b,v,i,n,t)==(1,192,192,0,0,8,5)
 if test=='delay':time.sleep(2)
 mv=11866 if test=='volt' else 12500
 ma=8000 if test=='watts' else 4544 if test=='volt' else 2200
 x[0],x[1],x[2],x[3],x[4]=mv,mv>>8,ma,ma>>8,int(test=='fault')
 return 3 if test=='short' else 8
lib.chestnut_phase(2)
assert lib.chestnut_start(1,send,b'bus-test',test.encode(),11900,100000000,5,50)==0
time.sleep(.12)
a,b=c.c_int(),c.c_int()
assert lib.chestnut_latest(c.byref(a),c.byref(b))==1
assert (a.value,b.value)==(12500,2200)
os._exit(0)
"""
  for case in ('ok', 'delay', 'short', 'volt', 'watts', 'fault'):
    proc = subprocess.run([sys.executable, '-c', script, case], cwd=tmp_path, capture_output=True, timeout=5)
    assert proc.returncode == (0 if case == 'ok' else 78), proc.stderr
    assert (tmp_path/case).exists() == (case != 'ok')
    if case == 'delay':
      assert b'deadline overrun' in proc.stderr
      record = (tmp_path/case).read_text()
      assert 'fault=-1' in record and 'timer=sample from=graph phase=graph' in record
      times = {key: int(value) for key, value in (item.split('=') for item in record.split() if '_us=' in item)}
      assert 0 < times['phase_us'] <= times['start_us'] <= times['io_us'] < times['mono_us']
      assert times['done_us'] == times['valid_us'] == 0
    if case == 'watts':
      record = (tmp_path/case).read_text()
      assert 'input reserve' in record and 'mv=12500 ma=8000 fault=0 cutoff_uw=100000000' in record
    if case == 'volt':
      assert 'mv=11866 ma=4544 fault=0' in (tmp_path/case).read_text()
    if case == 'fault':
      assert 'fault=1' in (tmp_path/case).read_text()


def test_latched_reason_retains_first_observer(tmp_path, monkeypatch):
  from openpilot.selfdrive.modeld import egpu_power_guard as guard
  monkeypatch.setattr(guard, 'TRIP', tmp_path/'trip')
  guard.latch_trip('stale bridge watchdog')
  guard.latch_trip('latched')
  assert guard.TRIP.read_text() == 'guard stale bridge watchdog'


def test_springbok_sends_warp_and_rotates_histories(monkeypatch):
  import sys
  from types import SimpleNamespace
  from unittest.mock import Mock

  device = Mock()
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device={'AMD': device}))
  e = object.__new__(op.Engine)
  e.chestnut, e.direct, e.guard = True, True, Mock()
  e.host = np.zeros(packages.HOST_HEADER, np.uint8)
  e.numpy_inputs = dict(tfm=np.ndarray((2, 3, 3), np.float32, buffer=e.host),
                        desire=np.ndarray(8, np.float32, buffer=e.host, offset=128),
                        traffic_convention=np.ndarray((1, 2), np.float32, buffer=e.host, offset=256),
                        action_t=np.ndarray((1, 2), np.float32, buffer=e.host, offset=384))
  e.image = np.zeros(packages.HOST_HEADER + 393216, np.uint8)
  e.previous = np.zeros(8, np.float32)
  e.inputs, e.upload, e.model, e.send = {}, Mock(), Mock(), Mock()
  e.count, e.parser = 18452, op.Parser()
  e.read_buffer, e.read = None, Mock()
  e.cpu_copy = None
  e.read.return_value._buffer.return_value.as_memoryview.side_effect = lambda: bytearray(e.count*4)
  e.fixed_warp = Mock()
  e.new_img = SimpleNamespace(dtype=np.uint8)
  e.fixed_warp.return_value.shape = (2, 6, 128, 256)
  e.fixed_warp.return_value.dtype = np.uint8
  e.fixed_warp.return_value._buffer.return_value.as_memoryview.return_value = bytes([71])*393216
  a, b = Mock(), Mock()
  e.history, e.outputs = {'q': a}, {'next_q': b}
  calls = []

  def bind(model, new_img, output_buffers, q):
    assert new_img is e.new_img
    target = output_buffers['next_q']
    return lambda: calls.append((q, target))

  monkeypatch.setattr(op, 'bind_static', bind)
  context = dict(desire_pulse=np.zeros(8), action_t=np.array([.3, .4]), traffic_convention=np.array([1., 0.]))
  matrices = {'img': np.eye(3), 'big_img': np.eye(3)}
  e.reset()
  for _ in range(3):
    e.run({}, matrices, context)
  assert calls == [(a, b), (b, a), (a, b)]
  assert e.send.call_count == 3 and e.guard.check.call_count == 7
  np.testing.assert_array_equal(e.image[:512], e.host)
  assert np.all(e.image[512:] == 71)
  e.reset()
  e.run({}, matrices, context)
  assert calls[-1] == (b, a) and device.synchronize.call_count == 2
  e.host = np.full_like(e.image, 82)
  e.run({}, matrices, dict(context, springbok_packed=True))
  np.testing.assert_array_equal(e.image, e.host)
  assert e.send.call_count == 5 and e.upload.call_count == e.fixed_warp.call_count == 4
  e.chestnut = False
  with pytest.raises(ValueError, match='shared Springbok'):
    e.run({}, matrices, dict(context, springbok_packed=True))


def test_springbok_wire_output_matches_full_parser():
  raw = np.random.default_rng(123).normal(size=(1, 18452)).astype(np.float32)
  plain = op.decode(op.Parser(), raw.copy(), raw.size)
  wire = op.pack_heads(raw, raw.size)
  actual = op.unpack_heads(op.Parser(), wire)
  assert actual.keys() == plain.keys()
  for name in plain:
    np.testing.assert_array_equal(plain[name], actual[name])
  for bad in (wire[:-1], wire+b'0', None, {}):
    with pytest.raises(ValueError):
      op.unpack_heads(op.Parser(), bad)
  raw[0, -10] = np.nan
  with pytest.raises(ValueError):
    op.pack_heads(raw, raw.size)
