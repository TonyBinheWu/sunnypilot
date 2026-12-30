"""The device's side of the owner's portal, without a car or a server."""
import json
import time
import uuid

import pytest

from openpilot.sunnypilot.formosalink.portal import Memory, ParkingRecorder, Portal, make_catalog
from openpilot.sunnypilot.formosalink.portal_protocol import digest, setting_value, validate_command, validate_report

HERE, THERE = ({"latitude": lat, "longitude": 121.5, "bearing": 90.} for lat in (25.03, 25.09))


def settings():
  def item(name, **more):
    return {"name": name, "ttitle": "名" + name, "etitle": name, "tdescr": "說明\n第二行", "edescr": "text", "min": 0, "max": 3, "default": 1, "unit": 1, **more}
  rows = [item("AutoEngage"), item("Gap", options={"zh-tw": ["近", "遠"], "en": ["Near", "Far"], "ko": ["a", "b"]}, max=1, control="select", risk="high"), item("Sound", default="en", min=None, max=None, unit=None)]
  return {"items_by_group": {"g": rows}, "categories": [{"zh-tw": "駕駛", "en": "Driving", "groups": [{"zh-tw": "啟動", "en": "Start", "sections": [{"items": ["AutoEngage", "Gap", "Missing"]}]}]}]}


class Page:
  def __init__(self):
    self.stored, self.goal, self.calls = {"AutoEngage": 1, "Gap": 0, "Sound": "en"}, None, []

  def settings(self):
    return settings()

  def values(self, names):
    return {n: self.stored[n] for n in names if n in self.stored}

  def set(self, name, value):
    self.calls.append((name, value))
    self.stored[name] = value

  def destination(self):
    return {"destination": self.goal, "route_state": "ready" if self.goal else "idle"}

  def go(self, data):
    self.goal = data

  def stop(self):
    self.goal = None


class Car:
  def __init__(self, folder):
    self.onroad, self.parked, self.allowed, self.at, self.page = False, True, True, None, Page()
    self.folder = folder
    self.start()

  def start(self):
    self.portal = Portal(self.folder, self.page, lambda: self.onroad, lambda: self.parked, lambda: self.allowed, lambda: self.at)

  def report(self, now=None, wall=1.8e9):
    value = self.portal.report(time.monotonic() if now is None else now, wall)
    return validate_report(json.loads(json.dumps(value)))

  def answer(self, command=None, place=True, navigation=False, sent=()):
    now = time.monotonic()
    if command:
      command = {"id": str(uuid.uuid4()), "expires_at": 1.8e9 + 20, **command}
    self.portal.answer({"server_time": 1.8e9, "wants": {"place": place, "navigation": navigation}, "known": {"catalog": None, "values": None}, "command": command,
                        "acknowledged": [], "parkings": list(sent)}, None, now)
    return self.portal.receipts[-1] if command else None


@pytest.fixture
def car(tmp_path):
  return Car(tmp_path)


def test_nothing_about_places_leaves_the_device_before_the_owner_agrees(car):
  car.onroad, car.parked, car.at = True, False, HERE
  car.report(0)
  car.onroad, car.parked = False, True
  report = car.report(10)
  assert report["parkings"] == [] and report["position"] is None and not (car.folder / "portal.json").exists()


def test_each_drive_leaves_one_place_until_the_server_has_it(car):
  car.answer(place=True)
  car.onroad, car.parked, car.at = True, False, HERE
  car.report(0)
  car.at = THERE
  car.report(3)
  car.report(63)  # a garage: no new position for a minute
  car.onroad = False
  assert car.report(66)["parkings"] == []  # the ignition is still on
  car.parked = True
  first = car.report(70, wall=1.8e9 + 70)["parkings"]
  assert [(p["latitude"], p["fix_age_s"], p["parked_at"]) for p in first] == [(25.09, 67, 1.8e9 + 70)]
  car.start()  # no network before the device went off
  again = car.report(5)["parkings"]
  assert again == first
  car.answer(sent=[first[0]["id"]])
  assert car.report(9)["parkings"] == []


def test_power_lost_with_the_ignition_and_consent_withdrawn(car):
  car.answer(place=True)
  car.onroad, car.parked, car.at = True, False, HERE
  car.report(0, wall=1.8e9)
  car.at, car.onroad, car.parked = None, False, True
  car.start()
  row = car.report(1, wall=1.8e9 + 3600)["parkings"][0]
  assert (row["latitude"], row["parked_at"]) == (25.03, 1.8e9)
  car.answer(place=False)
  assert car.report(2)["parkings"] == [] and json.loads((car.folder / "portal.json").read_text()) == {"sharing": False, "parkings": [], "drive": None}


def test_destination_while_driving(car):
  car.onroad, car.parked, car.at = True, False, HERE
  assert car.report()["navigation"] is None
  data = {"latitude": 25.1, "longitude": 121.6, "place_name": "公司", "route": "free"}
  assert car.answer({"kind": "navigate", "data": data}, navigation=True)["status"] == "applied"
  report = car.report()
  assert car.page.goal == data and report["navigation"] == {"destination": {k: data[k] for k in ("latitude", "longitude", "place_name")}, "state": "ready"} and report["position"] == HERE
  assert car.answer({"kind": "stop", "data": {}})["status"] == "applied" and car.page.goal is None


def test_a_command_is_done_once(car):
  command = {"id": str(uuid.uuid4()), "kind": "stop", "data": {}}
  car.answer(command)
  car.page.goal = {"x": 1}
  car.answer(command)
  assert car.page.goal == {"x": 1} and len(car.portal.receipts) == 1


@pytest.mark.parametrize("change,data,reason", [
  ({}, {}, "applied"), ({"parked": False}, {}, "not_parked"), ({"allowed": False}, {}, "local_disabled"), ({}, {"value": 9}, "invalid_value"), ({}, {"value": .5}, "invalid_value"),
  ({}, {"value": "x"}, "invalid_value"), ({}, {"expected": 0}, "conflict"), ({}, {"name": "ForceOffroad"}, "unknown_setting")])
def test_a_setting_changes_only_in_a_parked_car(car, change, data, reason):
  car.report()
  for key, value in change.items():
    setattr(car, key, value)
  assert car.answer({"kind": "set", "data": {"name": "AutoEngage", "value": 2, "expected": 1, **data}})["reason"] == reason
  assert car.page.calls == ([("AutoEngage", 2)] if reason == "applied" else [])


def test_an_old_setting_command_is_not_done(car):
  car.report()
  assert car.answer({"kind": "set", "expires_at": 1.8e9 - 1, "data": {"name": "AutoEngage", "value": 2, "expected": 1}})["reason"] == "expired"


def test_settings_are_sent_until_the_server_knows_them(car):
  report = car.report(0)
  assert report["values"] == {"AutoEngage": 1, "Gap": 0, "Sound": "en"} and report["catalog"]["menu"][0]["groups"][0]["names"] == ["AutoEngage", "Gap"]
  assert report["catalog"]["items"]["Gap"]["options"] == {"zh-TW": ["近", "遠"], "en": ["Near", "Far"]}
  car.portal.known = report["have"]
  assert car.report(1)["values"] is None and car.report(1)["catalog"] is None
  car.page.stored["Gap"] = 1
  assert car.report(30)["values"]["Gap"] == 1


def test_the_real_catalog_fits():
  from pathlib import Path
  source = json.loads((Path(__file__).resolve().parents[2] / "openpilot/selfdrive/carrot_settings.json").read_text(encoding="utf-8"))
  catalog = make_catalog({"items_by_group": {"all": source["params"]}, "categories": []})
  values = {k: v["default"] for k, v in catalog["items"].items()}
  have = {"catalog": digest(catalog), "values": digest(values)}
  report = {"version": 1, "parked": True, "editable": True, "parkings": [], "position": None, "navigation": None, "have": have, "catalog": catalog, "values": values, "receipts": []}
  validate_report(report)
  assert len(catalog["items"]) > 150 and len(json.dumps(report)) < 300_000


@pytest.mark.parametrize("change", [{"parked": None}, {"parked": False, "editable": True}, {"extra": 1}, {"position": {"latitude": 91, "longitude": 0, "bearing": None}}, {"values": {"A": float("nan")}}, {"have": {"catalog": "x", "values": None}},
                                    {"navigation": {"destination": None, "state": "<b>"}}])
def test_bad_reports(car, change):
  with pytest.raises((ValueError, TypeError)):
    validate_report({**car.report(), **change})


def test_bad_commands_and_values():
  good = {"id": str(uuid.uuid4()), "kind": "navigate", "expires_at": 1.8e9, "data": {"latitude": 1, "longitude": 2, "place_name": "", "route": "fast"}}
  validate_command(good, 1.8e9 - 5)
  for bad in ({"kind": "run"}, {"data": {}}, {"data": {**good["data"], "route": "x"}}, {"data": {**good["data"], "latitude": True}}, {"id": "1"}):
    with pytest.raises(ValueError):
      validate_command({**good, **bad}, 1.8e9)
  assert setting_value({"default": 1, "min": 0, "max": 1, "unit": 1}, True) == 1


def test_damaged_memory(tmp_path):
  (tmp_path / "portal.json").write_text('{"sharing": true, "parkings": [{}]')
  memory = Memory(tmp_path / "portal.json")
  ParkingRecorder(memory).update(False, True, None, 0, 0)
  assert memory.parkings == []
