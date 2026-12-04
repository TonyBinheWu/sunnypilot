import hashlib
import json
import os
from pathlib import Path
import sys

import pytest

from openpilot.selfdrive.modeld import egpu_power, precompiled_worker, sunny_worker


@pytest.fixture(autouse=True)
def clean_profile(monkeypatch):
  for name in ('AM_POWER_LIMIT', 'AM_PERF_LEVEL'):
    monkeypatch.delenv(name, raising=False)
  monkeypatch.setattr(os, 'environ', os.environ.copy())


@pytest.mark.parametrize('overrides', [{}, {'AM_POWER_LIMIT': '110'}, {'AM_POWER_LIMIT': '0'}, {'AM_PERF_LEVEL': 'low'},
                                       {'AM_PERF_LEVEL': 'high'}, {'AM_PERF_LEVEL': 'auto'}, {'AM_POWER_LIMIT': '125', 'AM_PERF_LEVEL': 'low'}])
def test_worker_preserves_explicit_profile(overrides, capsys):
  os.environ.update(overrides)
  egpu_power.configure_chestnut_power()
  expected = overrides or {'AM_POWER_LIMIT': '150'}
  assert {k: os.environ[k] for k in ('AM_POWER_LIMIT', 'AM_PERF_LEVEL') if k in os.environ} == expected
  captured = capsys.readouterr()
  assert not captured.out
  event = json.loads(captured.err.removeprefix('[eGPU] '))
  assert event['event'] == 'chestnut_power_request' and expected.items() <= event.items()


@pytest.fixture
def first_tinygrad_import(monkeypatch, tmp_path):
  # Stop where the pinned interpreter would first be imported, before opening real hardware.
  runtime = tmp_path / 'runtime'
  package = runtime / 'tinygrad'
  package.mkdir(parents=True)
  (package / '__init__.py').write_text(
    "import os\nraise RuntimeError(f\"driver import: {os.environ['DEV']} {os.getenv('AM_POWER_LIMIT')}\")\n")
  monkeypatch.delitem(sys.modules, 'tinygrad', raising=False)
  monkeypatch.setattr(sys, 'path', sys.path.copy())
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda: None)
  return runtime


@pytest.mark.parametrize('arch,sha,recovery,cap', [
  ('gfx1200', egpu_power.RUNTIME_SHA, False, '150'), ('gfx1200', egpu_power.RUNTIME_SHA, True, '150'),
  ('gfx1201', egpu_power.RUNTIME_SHA, False, 'None'), ('gfx1200', 'a' * 64, False, 'None')])
def test_precompiled_launch_before_driver_import(arch, sha, recovery, cap, monkeypatch, tmp_path, first_tinygrad_import):
  model = tmp_path / 'model.pkl'
  model.write_bytes(b'model')
  manifest = {'pickle': {'sha256': hashlib.sha256(b'model').hexdigest()}, 'runtime': {'sha256': sha},
              'gpu_arch': arch, 'format': 'comma-generic-onnx'}
  (tmp_path / 'installed.json').write_text(json.dumps(manifest))
  first_tinygrad_import.rename(tmp_path / ('runtime-' + sha[:16]))
  monkeypatch.setattr(sys, 'argv', ['', str(model), str(tmp_path / 'shared'), '1344', '760'] + (['--recovery'] if recovery else []))
  monkeypatch.setattr(sys, 'stdout', sys.stdout)
  monkeypatch.setattr(precompiled_worker.threading.Thread, 'start', lambda self: None)
  sys.path.insert(0, str(Path(precompiled_worker.__file__).parent))
  with pytest.raises(RuntimeError, match=rf'driver import: USB\+AMD:LLVM {cap}$'):
    precompiled_worker.main()


@pytest.mark.parametrize('key,device,cap', [('sunny-28-24-b42fec8f40', r'USB\+AMD:LLVM', '150'),
                                           ('sunny-28-10-8bb0a3156c', r'USB\+AMD:LLVM', '150'), ('small', 'QCOM', 'None')])
def test_sunny_launch_before_driver_import(key, device, cap, monkeypatch, first_tinygrad_import):
  library = sunny_worker.library
  entries = library.catalog()
  if key == 'small':
    key = next(k for k, entry in entries.items() if not entry['big'])
  warp = ('big_' if entries[key]['big'] else '') + 'driving_warp_1344x760_tinygrad.pkl'
  monkeypatch.setattr(library, 'runtime', lambda: first_tinygrad_import)
  monkeypatch.setattr(library, 'digest', lambda path: library.WARPS[warp][0] if path.name == warp else entries[key]['sha256'])
  with pytest.raises(RuntimeError, match=rf'driver import: {device} {cap}$'):
    sunny_worker.load_engine(key, 1344, 760)
