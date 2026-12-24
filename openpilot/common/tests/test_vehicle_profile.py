import json

import pytest

from openpilot.common.params import Params
from openpilot.common.vehicle_profile import BASIC, BASIC_SESSION, apply_vehicle_profile


@pytest.fixture
def params():
  params = Params()
  for key in params.all_keys():
    default = params.get_default_value(key)
    if default is not None:
      params.put(key, default)
  return params


def snapshot(params, keys=BASIC):
  return {key: params.get(key) for key in keys}


def test_every_basic_value_is_registered_with_its_type(params):
  for key, value in (BASIC | BASIC_SESSION).items():
    params.put(key, value)
    assert params.get(key) == value and type(params.get(key)) is type(value), key


@pytest.mark.parametrize("full", ["hyundai", "toyota"])
def test_other_brand_gets_basic_and_full_brands_get_their_settings_back(params, tmp_path, full):
  path = str(tmp_path / "state" / "backup.json")
  params.put("AutoTurnControl", 2)
  params.put("NNFF", 1)
  params.put("CruiseSpeed1", 40)
  before = snapshot(params)

  assert not apply_vehicle_profile(params, "tesla", path)
  assert all(params.get(key) in (None, value) for key, value in (BASIC | BASIC_SESSION).items())
  assert params.get("CruiseSpeed1") == 40
  first = json.loads(open(path).read())

  # A feature enabled on the web is off again next time, and does not replace the backup.
  params.put("AutoTurnControl", 1)
  assert not apply_vehicle_profile(params, "tesla", path)
  assert params.get("AutoTurnControl") == 0 and json.loads(open(path).read()) == first

  assert apply_vehicle_profile(params, full, path)
  assert snapshot(params) == before
  assert not (tmp_path / "state" / "backup.json").exists()


def test_full_brands_and_unrecognized_cars_change_nothing(params, tmp_path):
  path = str(tmp_path / "backup.json")
  params.put("AutoTurnControl", 2)
  before = snapshot(params, BASIC | BASIC_SESSION)
  assert all(apply_vehicle_profile(params, brand, path) for brand in ("hyundai", "toyota"))
  assert not apply_vehicle_profile(params, "mock", path)
  assert snapshot(params, BASIC | BASIC_SESSION) == before
  assert not list(tmp_path.iterdir())


def test_unwritable_backup_still_limits_other_brands(params, tmp_path):
  (tmp_path / "file").write_text("")
  params.put("AutoTurnControl", 2)
  assert not apply_vehicle_profile(params, "tesla", str(tmp_path / "file" / "backup.json"))
  assert params.get("AutoTurnControl") == 0
