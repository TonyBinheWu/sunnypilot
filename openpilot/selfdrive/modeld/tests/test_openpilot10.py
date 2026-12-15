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

  monkeypatch.setattr(guard, 'configure_guarded_load', no_power)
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
  prefix = 'big_' if big else ''
  for width, height in [(1344, 760), (1928, 1208)]:
    name = f'{prefix}driving_warp_{width}x{height}_tinygrad.pkl'
    warp = verified_metadata(root / f'{prefix}warp{width}.pkl', *packages.WARPS[name])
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
  engine.direct, engine.guard = True, None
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
