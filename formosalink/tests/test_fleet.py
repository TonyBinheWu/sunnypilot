"""The device's part in the fleet overview: nothing without permission, nothing private, and leaving works from both sides."""
import json
from pathlib import Path

import pytest

from openpilot.sunnypilot.formosalink.fleet import ALERT, EVERY, FAULTS, KEY, LEFT, NOTICE, Fleet, language
from openpilot.sunnypilot.formosalink.fleet_protocol import FAULTS as KINDS
from openpilot.sunnypilot.formosalink.fleet_protocol import private, validate_report
from openpilot.sunnypilot.formosalink.portal import make_catalog

ROOT = Path(__file__).resolve().parents[2]


class Params(dict):
  def get_bool(self, key):
    return bool(self.get(key))


@pytest.fixture
def made(tmp_path):
  told, asked = [], []

  def recommended():
    asked.append(1)
    return {"ShowLaneInfo": 2, "DeviceSceneDim": True, "WifiPassword": 1, "Text": "x"}
  params = Params({KEY: True, "CarName": "KIA_EV6", "CarVin": "KNDC3DLC5N5000000", "DongleId": "abcdef0123456789"})
  return Fleet(tmp_path, params, recommended, lambda: 1_767_000_000, lambda: told.append(1)), params, told, asked


def test_asks_first_and_tells_the_owner_once(made, tmp_path):
  fleet, params, told, asked = made
  assert fleet.report(0) == {"version": 1, "allowed": True, "report": None} and not asked
  assert fleet.answer({"wanted": True}) == 0 and told == [1]
  report = fleet.report(1)["report"]
  assert report == {"car": "KIA_EV6", "recommended": {"ShowLaneInfo": 2, "DeviceSceneDim": True}, "faults": [], "updated_at": 1_767_000_000}
  assert fleet.answer({"wanted": True}) == EVERY and told == [1]
  again = Fleet(tmp_path, params, dict, lambda: None, lambda: told.append(2))
  again.answer({"wanted": True})
  assert told == [1]


def test_leaving_on_the_device_and_on_the_website(made):
  fleet, params, _, _ = made
  fleet.answer({"wanted": True})
  params[KEY] = False
  assert fleet.report(1) == {"version": 1, "allowed": False, "report": None} and fleet.answer({"wanted": False}) == LEFT
  params[KEY] = True
  assert fleet.report(2)["report"] is None
  assert fleet.answer({"wanted": False}) == EVERY and fleet.report(3)["report"] is None


def test_a_server_cannot_overrule_the_switch(made):
  fleet, params, told, _ = made
  params[KEY] = False
  assert fleet.answer({"wanted": True}) == LEFT and fleet.report(1)["report"] is None and not told
  for reply in ({}, {"wanted": 1}, {"wanted": True, "command": "x"}, [], None):
    with pytest.raises(ValueError):
      fleet.answer(reply)


def test_faults_by_kind_without_their_details(made):
  fleet, params, _, _ = made
  fleet.answer({"wanted": True})
  params["Offroad_CarrotAutoUpdateFailed"] = {"text": "secret path", "extra": "/data/x"}
  assert fleet.report(1)["report"]["faults"] == ["auto_update"] and "secret" not in json.dumps(fleet.report(2))
  assert set(FAULTS.values()) == set(KINDS)


def test_the_last_recommendation_stays_while_driving(made):
  fleet, _, _, asked = made
  fleet.answer({"wanted": True})
  first = fleet.report(0)["report"]["recommended"]

  def refused():
    raise OSError
  fleet.recommended = refused
  assert fleet.report(1000)["report"]["recommended"] == first and len(asked) == 1


@pytest.mark.parametrize("name", ["", "MOCK", None, b"KIA_EV6", "a b", "KIA_EV6\n"])
def test_car_names(made, name):
  fleet, params, _, _ = made
  params["CarName"] = name
  assert fleet.car() == ("KIA_EV6" if name == b"KIA_EV6" else None)


def test_the_format_has_no_room_for_more():
  good = {"car": "KIA_EV6", "recommended": None, "faults": [], "updated_at": None}
  assert validate_report({"version": 1, "allowed": True, "report": good})
  for bad in ({**good, "vin": "x"}, {**good, "car": "kia ev6"}, {**good, "faults": ["other"]}, {**good, "faults": ["update"] * 2}, {**good, "updated_at": 5},
              {**good, "recommended": {"MapboxToken": 1}}, {**good, "recommended": {"X": "text"}}, {**good, "recommended": {"X": 1e99}}):
    with pytest.raises(ValueError):
      validate_report({"version": 1, "allowed": True, "report": bad})
  with pytest.raises(ValueError):
    validate_report({"version": 1, "allowed": False, "report": good})


def test_private_settings_stay_in_the_car():
  for name in ("GithubSshKeys", "WifiSsid", "CarVin", "DongleId", "HardwareSerial", "MapboxToken", "CarrotExceptionDiscordWebhookUrl", "LastGPSPosition", "NavDestination", "ApiKey"):
    assert private(name), name
  rows = json.loads((ROOT / "openpilot/selfdrive/carrot_settings.json").read_text(encoding="utf-8"))["params"]
  assert not [p["name"] for p in rows if private(p["name"])]
  catalog = make_catalog({"items_by_group": {"a": [{"name": "MapboxToken", "default": ""}, {"name": "ShowLaneInfo", "default": 1}]}})
  assert set(catalog["items"]) == {"ShowLaneInfo"}


def test_the_switch_and_the_notice_exist_on_the_device():
  keys = (ROOT / "openpilot/common/params_keys.h").read_text(encoding="utf-8")
  assert '{"FormosaLinkFleet", {PERSISTENT, BOOL, "1"}}' in keys and f'"{ALERT}"' in keys and all(f'"{key}"' in keys for key in FAULTS)
  alerts = json.loads((ROOT / "openpilot/selfdrive/selfdrived/alerts_offroad.json").read_text(encoding="utf-8"))
  assert alerts[ALERT]["text"] == "%1" and ALERT not in FAULTS
  assert [language(c) for c in ("zh-CHT", "main_zh-CHT", "ja", "main_en", None, b"zh-CHT")] == ["zh-TW", "zh-TW", "ja", "en", "en", "zh-TW"] and set(NOTICE) == {"zh-TW", "en", "ja"}
