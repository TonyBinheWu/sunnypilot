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


@pytest.mark.parametrize('value,expected', [(None, 90), ('150', 90), ('95', 90), ('90', 90), ('85', 85), ('65', 65)])
@pytest.mark.parametrize('clocks', [None, 'auto', 'low', 'high'])
def test_power_limit_before_import(value, expected, clocks, monkeypatch, capsys):
  monkeypatch.setattr(egpu_power, 'preflight', lambda: None)
  if value is not None:
    monkeypatch.setenv('AM_POWER_LIMIT', value)
  if clocks is not None:
    monkeypatch.setenv('AM_PERF_LEVEL', clocks)
  assert egpu_power.configure_chestnut_power() == expected
  assert os.environ['AM_POWER_LIMIT'] == str(expected) and os.environ['AM_PERF_LEVEL'] == 'auto'
  event = json.loads(capsys.readouterr().err.removeprefix('[eGPU] '))
  assert event['event'] == 'chestnut_power_request' and event['AM_POWER_LIMIT'] == str(expected)


@pytest.mark.parametrize('value', ['0', '-1', '', 'nan', 'inf', '91.5', '9e1', '0xff', '９０', '9' * 1024])
def test_bad_profile_fails_before_usb(value, monkeypatch):
  monkeypatch.setattr(egpu_power, 'preflight', lambda: pytest.fail('unexpected USB access'))
  monkeypatch.setenv('AM_POWER_LIMIT', value)
  with pytest.raises(egpu_power.PowerFault):
    egpu_power.configure_chestnut_power()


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
  monkeypatch.setattr(egpu_power, 'preflight', lambda: None)
  return runtime


@pytest.mark.parametrize('recovery', [False, True])
def test_precompiled_launch_before_driver_import(recovery, monkeypatch, tmp_path, first_tinygrad_import):
  from openpilot.selfdrive.modeld.egpu_usb_wait import RUNTIME_SHA
  arch, sha, cap = 'gfx1200', RUNTIME_SHA, '90'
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


@pytest.mark.parametrize('key,device,cap', [('sunny-28-24-b42fec8f40', r'USB\+AMD:LLVM', '90'),
                                          ('sunny-28-10-8bb0a3156c', r'USB\+AMD:LLVM', '90'),
                                          ('small', 'QCOM', 'None')])
def test_sunny_launch_before_driver_import(key, device, cap, monkeypatch, first_tinygrad_import):
  if key == 'small':
    monkeypatch.setattr(egpu_power, 'preflight', lambda: pytest.fail('local model must not touch USB'))
  library = sunny_worker.library
  entries = library.catalog()
  if key == 'small':
    key = next(k for k, entry in entries.items() if not entry['big'])
  warp = ('big_' if entries[key]['big'] else '') + 'driving_warp_1344x760_tinygrad.pkl'
  monkeypatch.setattr(library, 'runtime', lambda: first_tinygrad_import)
  monkeypatch.setattr(library, 'digest', lambda path: library.WARPS[warp][0] if path.name == warp else entries[key]['sha256'])
  with pytest.raises(RuntimeError, match=rf'driver import: {device} {cap}$'):
    sunny_worker.load_engine(key, 1344, 760)
