import hashlib
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from openpilot.cereal import car
from openpilot.selfdrive.modeld import egpu_power, precompiled_worker, sunny_worker


@pytest.fixture(autouse=True)
def clean_profile(monkeypatch):
  for name in ('AM_POWER_LIMIT', 'AM_PERF_LEVEL'):
    monkeypatch.delenv(name, raising=False)
  monkeypatch.setattr(os, 'environ', os.environ.copy())


def car_params(brand, fingerprint, *, not_car=False):
  return car.CarParams.new_message(brand=brand, carFingerprint=fingerprint, notCar=not_car).to_bytes()


@pytest.fixture
def vehicle(monkeypatch):
  values = {}
  params = SimpleNamespace(get=values.get, get_bool=lambda key: bool(values.get(key)))
  monkeypatch.setitem(sys.modules, 'openpilot.common.params', SimpleNamespace(Params=lambda: params))
  return values


@pytest.mark.parametrize('brand,name,expected', [('toyota', 'TOYOTA_RAV4_TSS2', True), ('toyota', 'LEXUS_ES_TSS2', True),
                                               ('hyundai', 'KIA_EV6', False), ('hyundai', 'KIA_SORENTO_2024', False),
                                               ('hyundai', 'HYUNDAI_IONIQ_5', False), ('hyundai', 'GENESIS_GV60', False),
                                               ('mock', 'MOCK', False), ('other', 'TOYOTA_RAV4_TSS2', False)])
def test_power_scope_across_fingerprints(vehicle, brand, name, expected):
  vehicle.update(CarParams=car_params(brand, name), CarName=name, IsOnroad=True)
  assert egpu_power.chestnut_power_env() == ({'AM_POWER_LIMIT': '150'} if expected else {})


def test_only_use_corroborated_cache_when_parked(vehicle):
  toyota = car_params('toyota', 'TOYOTA_RAV4_TSS2')
  vehicle.update(CarName='TOYOTA_RAV4_TSS2', CarParamsPersistent=toyota)
  assert egpu_power.chestnut_power_env() == {'AM_POWER_LIMIT': '150'}
  vehicle.update(IsOnroad=True)
  assert egpu_power.chestnut_power_env() == {}
  vehicle.update(CarParams=car_params('hyundai', 'KIA_EV6'))
  assert egpu_power.chestnut_power_env() == {}
  vehicle.update(IsOnroad=False, CarName='KIA_EV6', CarParams=None)
  assert egpu_power.chestnut_power_env() == {}
  vehicle.update(CarParams=toyota)
  assert egpu_power.chestnut_power_env() == {}


@pytest.mark.parametrize('raw', [None, b'corrupt', car_params('toyota', 'TOYOTA_RAV4_TSS2', not_car=True)])
def test_missing_or_invalid_identity_keeps_driver_default(vehicle, raw, capsys):
  vehicle.update(CarParams=raw, IsOnroad=True)
  egpu_power.configure_chestnut_power()
  assert 'AM_POWER_LIMIT' not in os.environ and 'AM_PERF_LEVEL' not in os.environ
  assert 'chestnut_driver_default' in capsys.readouterr().err


@pytest.mark.parametrize('overrides', [{}, {'AM_POWER_LIMIT': '110'}, {'AM_POWER_LIMIT': '0'}, {'AM_PERF_LEVEL': 'low'},
                                       {'AM_PERF_LEVEL': 'high'}, {'AM_PERF_LEVEL': 'auto'}, {'AM_POWER_LIMIT': '125', 'AM_PERF_LEVEL': 'low'}])
def test_worker_preserves_explicit_profile(overrides, capsys, vehicle):
  vehicle.update(CarParams=car_params('toyota', 'LEXUS_ES_TSS2'))
  os.environ.update(overrides)
  egpu_power.configure_chestnut_power()
  expected = overrides or {'AM_POWER_LIMIT': '150'}
  assert {k: os.environ[k] for k in ('AM_POWER_LIMIT', 'AM_PERF_LEVEL') if k in os.environ} == expected
  captured = capsys.readouterr()
  assert not captured.out
  event = json.loads(captured.err.removeprefix('[eGPU] '))
  assert event['event'] == 'chestnut_power_request' and expected.items() <= event.items()


def test_kia_keeps_manual_override(vehicle):
  vehicle.update(CarParams=car_params('hyundai', 'KIA_EV6'))
  os.environ['AM_PERF_LEVEL'] = 'auto'
  assert egpu_power.chestnut_power_env() == {'AM_PERF_LEVEL': 'auto'}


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
  monkeypatch.setattr(precompiled_worker, 'claim_gpu_owner', lambda backend='sunny': None)
  return runtime


@pytest.mark.parametrize('arch,sha,recovery,brand,name,cap', [
  ('gfx1200', egpu_power.RUNTIME_SHA, False, 'toyota', 'TOYOTA_RAV4_TSS2', '150'),
  ('gfx1200', egpu_power.RUNTIME_SHA, True, 'toyota', 'LEXUS_ES', '150'),
  ('gfx1200', egpu_power.RUNTIME_SHA, False, 'hyundai', 'KIA_EV6', 'None'),
  ('gfx1200', egpu_power.RUNTIME_SHA, True, 'hyundai', 'HYUNDAI_IONIQ_5', 'None'),
  ('gfx1201', egpu_power.RUNTIME_SHA, False, 'toyota', 'LEXUS_ES', 'None'), ('gfx1200', 'a' * 64, False, 'toyota', 'LEXUS_ES', 'None')])
def test_precompiled_launch_before_driver_import(arch, sha, recovery, brand, name, cap, monkeypatch, tmp_path, first_tinygrad_import, vehicle):
  vehicle.update(CarParams=car_params(brand, name))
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


@pytest.mark.parametrize('key,device,brand,name,cap', [('sunny-28-24-b42fec8f40', r'USB\+AMD:LLVM', 'toyota', 'LEXUS_ES', '150'),
  ('sunny-28-10-8bb0a3156c', r'USB\+AMD:LLVM', 'toyota', 'TOYOTA_RAV4_TSS2', '150'),
  ('sunny-28-24-b42fec8f40', r'USB\+AMD:LLVM', 'hyundai', 'KIA_EV6', 'None'),
  ('sunny-28-10-8bb0a3156c', r'USB\+AMD:LLVM', 'hyundai', 'HYUNDAI_IONIQ_5', 'None'), ('small', 'QCOM', 'toyota', 'LEXUS_ES', 'None')])
def test_sunny_launch_before_driver_import(key, device, brand, name, cap, monkeypatch, first_tinygrad_import, vehicle):
  vehicle.update(CarParams=car_params(brand, name))
  library = sunny_worker.library
  entries = library.catalog()
  if key == 'small':
    key = next(k for k, entry in entries.items() if not entry['big'])
  warp = ('big_' if entries[key]['big'] else '') + 'driving_warp_1344x760_tinygrad.pkl'
  monkeypatch.setattr(library, 'runtime', lambda: first_tinygrad_import)
  monkeypatch.setattr(library, 'digest', lambda path: library.WARPS[warp][0] if path.name == warp else entries[key]['sha256'])
  with pytest.raises(RuntimeError, match=rf'driver import: {device} {cap}$'):
    sunny_worker.load_engine(key, 1344, 760)
