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
    assert url == packages.PREFIX[big] + dest.name
    assert dest.name.startswith('big_') == big and packages.WARPS[dest.name][0] == digest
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
    prefix = 'big_' if big else ''
    name = f'{prefix}driving_warp_{width}x{height}_tinygrad.pkl'
    warp = verified_metadata(root / f'{prefix}warp{width}.pkl', *packages.WARPS[name])
    stride, y, uv, _ = get_nv12_info(width, height)
    frame_size = stride * (y + uv)
    _, count = op.check_specs(jit, warp, big, frame_size)
    wrong = '' if big else 'big_'
    other = verified_metadata(root / f'{wrong}warp{width}.pkl', *packages.WARPS[f'{wrong}driving_warp_{width}x{height}_tinygrad.pkl'])
    with pytest.raises(ValueError):
      op.check_specs(jit, other, big, frame_size)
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
  # Force a collision on the second sample. Release the real competing lock
  # immediately after the first failed probe, or keep it for the whole test.
  (tmp_path/'collision.c').write_text("""
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <unistd.h>
#include <pthread.h>
#include <sys/stat.h>
#include <sys/inotify.h>
int __real_lstat(const char *path, struct stat *buf);
int __wrap_lstat(const char *path, struct stat *buf) {
  if (gettid() != getpid() && !strcmp(getenv("COLLISION"), "lookup_pause")) usleep(40000);
  if (gettid() == getpid() && !strcmp(getenv("COLLISION"), "reader_pause_armed")) usleep(40000);
  return __real_lstat(path, buf);
}
ssize_t __real_read(int fd, void *buf, size_t len);
ssize_t __wrap_read(int fd, void *buf, size_t len) {
  if (gettid() == getpid() && !strcmp(getenv("COLLISION"), "reader_error")) { errno = EIO; return -1; }
  if (!strcmp(getenv("COLLISION"), "overflow") ||
      (gettid() == getpid() && !strcmp(getenv("COLLISION"), "reader_overflow"))) {
    struct inotify_event val = {.wd = -1, .mask = IN_Q_OVERFLOW};
    memcpy(buf, &val, sizeof(val));
    return sizeof(val);
  }
  return __real_read(fd, buf, len);
}
int __real_pthread_cond_timedwait(pthread_cond_t *, pthread_mutex_t *, const struct timespec *);
int __wrap_pthread_cond_timedwait(pthread_cond_t *c, pthread_mutex_t *m, const struct timespec *ts) {
  int rc = __real_pthread_cond_timedwait(c, m, ts);
  if (rc == 0 && gettid() == getpid() && !strcmp(getenv("COLLISION"), "late_waiter")) usleep(10000);
  return rc;
}
int __real_flock(int fd, int op);
int __wrap_flock(int fd, int op) {
  static int probes;
  if (op == (LOCK_EX | LOCK_NB) && ++probes == 2) {
    const char *test = getenv("COLLISION");
    if (!strcmp(test, "interrupted")) { errno = EINTR; return -1; }
    if (!strcmp(test, "badfd")) { errno = EBADF; return -1; }
    if (!strcmp(test, "brief") || !strcmp(test, "held")) {
      int other = open("bus-test", O_RDWR);
      if (other < 0 || __real_flock(other, op)) abort();
      if (__real_flock(fd, op) != -1 || errno != EWOULDBLOCK) abort();
      if (!strcmp(test, "brief")) close(other);
      errno = EWOULDBLOCK;
      return -1;
    }
  }
  if (op == LOCK_UN && !strcmp(getenv("COLLISION"), "unlock_pause")) usleep(40000);
  return __real_flock(fd, op);
}
""")
  subprocess.run(['cc', '-shared', '-fPIC', '-Wall', '-Wextra', '-Werror', '-pthread', str(source),
                  'collision.c', '-Wl,--wrap=lstat', '-Wl,--wrap=read', '-Wl,--wrap=flock', '-Wl,--wrap=pthread_cond_timedwait', '-o', 'watch.so'],
                 check=True, cwd=tmp_path)
  # Real native monitor, fake transfer, private lock and latch per subprocess.
  script = """
import ctypes as c,sys,time,os
test=sys.argv[1]
os.environ['COLLISION']=test
polls=[]
lib=c.CDLL('./watch.so')
@c.CFUNCTYPE(c.c_int,c.c_void_p,c.c_uint8,c.c_uint8,c.c_uint16,c.c_uint16,c.POINTER(c.c_ubyte),c.c_uint16,c.c_uint)
def send(h,r,b,v,i,x,n,t):
 assert (h,r,b,v,i,n,t)==(1,192,192,0,0,8,5)
 polls.append(time.monotonic())
 if test in ('held','badfd') and len(polls)>1:os._exit(99)
 if test=='delay' or (test=='blocked' and len(polls)>1):time.sleep(2)
 mv=11800 if test=='volt' else 12500
 ma=8000 if test=='watts' else 2200
 x[0],x[1],x[2],x[3],x[4]=mv,mv>>8,ma,ma>>8,int(test=='fault')
 return 3 if test=='short' else 8
if test=='existing':open(test,'wb').close()
rc=lib.chestnut_start(1,send,b'bus-test',os.path.abspath(test).encode(),11900,100000000,5,50)
if test=='existing':os._exit(0 if rc==-1 and not polls else 99)
assert rc==0
if test in ('transient','noise'):
 open('unrelated','wb').close()
 os.replace('unrelated',test if test=='transient' else test+'.other')
 os.unlink(test if test=='transient' else test+'.other')
if test in ('ok','blocked','brief','interrupted','dangling','late_waiter'):
 for _ in range(50):
  if polls:break
  time.sleep(.001)
 for _ in range(5):
  time.sleep(.004)
  old=len(polls)
  assert lib.chestnut_before_upload()==1 and len(polls)>old
 count=len(polls)
time.sleep(.12)
if test=='ok':assert len(polls)>=count+4
if test=='dangling':
 os.symlink('missing-marker-target',test)
 time.sleep(.2)
 os._exit(99)
a,b=c.c_int(),c.c_int()
assert lib.chestnut_latest(c.byref(a),c.byref(b))==1
assert (a.value,b.value)==(12500,2200)
peaks=[c.c_int(-1) for _ in range(3)]
lib.chestnut_peaks(*(c.byref(t) for t in peaks))
assert all(0<=t.value<5000 for t in peaks),peaks
post=[c.c_int(-1) for _ in range(3)]
lib.chestnut_post_peaks(*(c.byref(t) for t in post))
assert all(0<=t.value<5000 for t in post),post
read=c.PYFUNCTYPE(c.c_int,c.POINTER(c.c_int),c.POINTER(c.c_int))(('chestnut_checked_latest',lib))
if test=='reader_pause':os.environ['COLLISION']='reader_pause_armed'
if test=='reader_transient':
 open('staged','wb').close()
 os.replace('staged',test)
 os.unlink(test)
before=time.monotonic_ns()
assert read(c.byref(a),c.byref(b))==1
after=time.monotonic_ns()
if test=='reader_pause':assert 0<=after-before<5000000
ticks=[c.c_int64() for _ in range(3)]
lib.chestnut_snapshot_times(*(c.byref(t) for t in ticks))
enter,events,done=[t.value for t in ticks]
assert before<=enter<=events<=done<=after
assert (a.value,b.value)==(12500,2200)
os._exit(0)
"""
  healthy = ('ok', 'brief', 'interrupted', 'lookup_pause', 'noise', 'reader_pause')
  for case in (*healthy, 'transient', 'existing', 'overflow', 'reader_transient', 'reader_error', 'reader_overflow',
               'held', 'badfd', 'delay', 'blocked', 'short', 'volt', 'watts', 'fault', 'dangling', 'unlock_pause', 'late_waiter'):
    proc = subprocess.run([sys.executable, '-c', script, case], cwd=tmp_path, capture_output=True, timeout=5)
    if case == 'existing':
      assert proc.returncode == 0 and (tmp_path/case).read_bytes() == b''
      continue
    assert proc.returncode == (0 if case in healthy else 78), (case, proc.stderr)
    if case == 'late_waiter':
      assert b'pre-upload timeout' in proc.stderr and b'phase=waiter' in proc.stderr and b'wake_after_publish_us=' in proc.stderr
    if case == 'unlock_pause':
      assert b'returned=1 unlocked=0' in proc.stderr and b'unlock_us=' in proc.stderr and b'cpu_us=' in proc.stderr
    if case == 'dangling':
      assert (tmp_path/case).is_symlink() and b'latched' in proc.stderr
      continue
    assert (tmp_path/case).exists() == (case not in healthy)
    if case not in healthy:
      from openpilot.common.egpu_diagnostics import WATCHDOG_REASONS
      pid, reason = (tmp_path/case).read_text().split(':')
      assert int(pid) > 0 and reason in WATCHDOG_REASONS
      expected = {'transient': 'latched', 'reader_transient': 'latched', 'reader_error': 'latch watch',
                  'reader_overflow': 'latch watch', 'overflow': 'latch watch', 'held': 'bus busy', 'badfd': 'bus lock', 'volt': 'supply fault', 'fault': 'supply fault',
                  'watts': 'input reserve', 'short': 'USB status', 'delay': 'deadline overrun'}
      if case in expected:
        assert reason == expected[case]
    if case == 'delay':
      assert b'deadline overrun' in proc.stderr and b'ep0_us=' in proc.stderr and b'returned=0' in proc.stderr


def test_springbok_warps_on_amd_and_rotates_histories(monkeypatch):
  import sys
  from types import SimpleNamespace
  from unittest.mock import Mock

  device = Mock()
  monkeypatch.setitem(sys.modules, 'tinygrad', SimpleNamespace(Device={'AMD': device}))
  e = object.__new__(op.Engine)
  e.chestnut, e.direct, e.guard = True, True, Mock()
  e.guard.before_upload.return_value = 1
  e.host = np.zeros(packages.HOST_HEADER, np.uint8)
  e.numpy_inputs = dict(tfm=np.ndarray((2, 3, 3), np.float32, buffer=e.host),
                        desire=np.ndarray(8, np.float32, buffer=e.host, offset=128),
                        traffic_convention=np.ndarray((1, 2), np.float32, buffer=e.host, offset=256),
                        action_t=np.ndarray((1, 2), np.float32, buffer=e.host, offset=384))
  e.previous = np.zeros(8, np.float32)
  e.inputs, e.upload, e.model = {}, Mock(), Mock()
  e.count, e.parser = 18452, op.Parser()
  e.read_buffer, e.read = None, Mock()
  e.read.return_value.numpy.return_value = np.zeros((1, e.count), np.float32)
  e.fixed_warp = Mock()
  e.new_img, e.warp_buffer, e.image_dtype = None, None, np.uint8
  e.fixed_warp.return_value.device = 'AMD'
  e.fixed_warp.return_value.shape = (2, 6, 128, 256)
  e.fixed_warp.return_value.dtype = np.uint8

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
  assert e.upload.call_count == e.fixed_warp.call_count == 3 and e.guard.check.call_count == 6
  e.fixed_warp.return_value._buffer.return_value.as_memoryview.assert_not_called()
  e.reset()
  e.run({}, matrices, context)
  assert calls[-1] == (b, a) and device.synchronize.call_count == 1
  e.fixed_warp.return_value._buffer.return_value = object()
  with pytest.raises(ValueError, match='Changed AMD'):
    e.run({}, matrices, context)
  e.fixed_warp.return_value.device = 'QCOM'
  with pytest.raises(ValueError, match='Unexpected AMD'):
    e.run({}, matrices, context)
  assert len(calls) == 4
  assert e.guard.before_upload.call_count == e.upload.call_count == 6
  e.guard.before_upload.return_value = 0
  with pytest.raises(RuntimeError, match='rejected camera upload'):
    e.run({}, matrices, context)
  assert e.upload.call_count == 6


def test_springbok_refreshes_power_while_loading_standby(monkeypatch):
  from types import SimpleNamespace
  from unittest.mock import Mock
  ticks = iter([1., 1.93, 2.85])
  monkeypatch.setattr(sunny_worker, 'time', SimpleNamespace(monotonic=lambda: next(ticks)))
  conn = Mock()
  conn.poll.side_effect = [False, False, True]
  guard = Mock(check_at=2.)
  deadlines = iter([2.93, 3.85])

  def refresh():
    assert guard.check_at is None
    guard.check_at = next(deadlines)

  guard.check.side_effect = refresh
  sunny_worker.wait_for_springbok_input(conn, guard)
  assert guard.check.call_count == 2 and guard.check_at == 3.85
  assert [c.args[0] for c in conn.poll.call_args_list] == pytest.approx([.92, .92, .92])
  conn.recv.assert_not_called()
  guard.before_upload.assert_not_called()


def test_springbok_pending_input_or_fault_during_standby(monkeypatch):
  from types import SimpleNamespace
  from unittest.mock import Mock
  monkeypatch.setattr(sunny_worker, 'time', SimpleNamespace(monotonic=lambda: 3.))
  conn, guard = Mock(), Mock(check_at=2.)
  conn.poll.return_value = True
  sunny_worker.wait_for_springbok_input(conn, guard)
  conn.poll.assert_called_once_with(0.)
  guard.check.assert_not_called()
  assert guard.check_at == 2.
  conn.poll.return_value = False
  guard.check.side_effect = RuntimeError('power fault')
  with pytest.raises(RuntimeError, match='power fault'):
    sunny_worker.wait_for_springbok_input(conn, guard)
  conn.recv.assert_not_called()
  guard.before_upload.assert_not_called()
