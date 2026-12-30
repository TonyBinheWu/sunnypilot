"""The trip log, without a car."""
import json

import pytest

from openpilot.sunnypilot.formosalink.portal_protocol import MAX_PATH, trip, validate_command, validate_report
from openpilot.sunnypilot.formosalink.trips import TripLog

NOON = 1.8e9


def drive(log, seconds, speed=20., start=0., assisted=True, level=None, north=25.):
  for i in range(int(seconds * 5)):
    now = start + i / 5
    log.add(now, NOON + now, speed, assisted, assisted, (north + now * speed / 111195, 121.5), level)


@pytest.fixture
def log(tmp_path):
  value = TripLog(tmp_path / "trips.json")
  value.allow(True)
  return value


def test_nothing_without_consent(tmp_path):
  log = TripLog(tmp_path / "trips.json")
  drive(log, 60)
  log.end()
  assert log.first(9) == [] and not (tmp_path / "trips.json").exists()


def test_a_drive_becomes_one_trip(log):
  drive(log, 100, level=80.)
  drive(log, 50, start=100., assisted=False, level=78.)
  log.end()
  log.end()
  row, = log.first(9)
  assert trip(row) == row and 2950 < row["driven_m"] < 3010 and 1950 < row["assisted_m"] < 2010
  assert row["takeovers"] == 1 and row["max_kph"] == 72 and 145 < row["moving_s"] <= 150 and (row["level_start"], row["level_end"]) == (80, 78)
  assert 50 < len(row["path"]) < 130


def test_short_moves_and_gaps_do_not_count(log):
  drive(log, 5)
  log.end()
  assert log.first(9) == []
  drive(log, 20)
  drive(log, 20, start=500.)  # nothing heard in between
  log.end()
  assert log.first(9)[0]["driven_m"] < 810


def test_a_long_way_keeps_its_ends_and_stays_small(log):
  drive(log, 4000, speed=30.)
  log.end()
  path = log.first(1)[0]["path"]
  assert MAX_PATH / 3 < len(path) <= MAX_PATH and path[0][0] == 25. and path[-1][0] > 26.05


def test_power_loss_keeps_the_drive_and_sending_removes_it(log, tmp_path):
  drive(log, 200)
  again = TripLog(tmp_path / "trips.json")
  row, = again.first(9)
  assert row["driven_m"] > 1000 and again.current is None
  again.sent([row["id"]])
  assert TripLog(tmp_path / "trips.json").first(9) == []


def test_withdrawn_consent_erases_everything(log, tmp_path):
  drive(log, 100)
  log.end()
  log.allow(False)
  assert log.first(9) == [] and json.loads((tmp_path / "trips.json").read_text())["waiting"] == []


def test_wrong_clock_records_nothing(log):
  for i in range(100):
    log.add(i / 5, 1000., 20., True, True, None)
  assert log.current is None


def test_stops_in_a_command():
  goal = {"latitude": 25., "longitude": 121.5, "place_name": "家", "route": "fast"}
  command = {"id": "0b2ad7a0-6f2f-4a53-a6a8-6ac2f6e5a8d3", "kind": "navigate", "expires_at": NOON + 60}
  stop = {"latitude": 25.1, "longitude": 121.5, "place_name": "麵店"}
  assert validate_command({**command, "data": goal}, NOON)["data"]["stops"] == []
  assert validate_command({**command, "data": {**goal, "stops": [stop]}}, NOON)["data"]["stops"] == [stop]
  for bad in ([stop] * 6, "x", [{"latitude": 1}]):
    with pytest.raises(ValueError):
      validate_command({**command, "data": {**goal, "stops": bad}}, NOON)


def test_reports_of_older_devices_are_still_read():
  old = {"version": 1, "parked": False, "editable": False, "parkings": [], "position": None, "navigation": {"destination": None, "state": "idle"},
         "have": {"catalog": None, "values": None}, "catalog": None, "values": None, "receipts": []}
  value = validate_report(old)
  assert value["trips"] == [] and value["energy"] is None and value["navigation"]["stops"] == []
