import time
from types import SimpleNamespace as NS

import pytest

from openpilot.common import restart_guard as guard


def car(gear="park", v=0.0, started=True, ignition=True, enabled=False, stale=()):
  """Live state of a car; the services in stale have not reported for a while."""
  now = time.monotonic()
  data = {
    "deviceState": NS(started=started),
    "pandaStates": [NS(ignitionLine=ignition, ignitionCan=False)],
    "carState": NS(canValid=True, gearShifter=gear, vEgo=v, vEgoRaw=v, standstill=v == 0),
    "carControl": NS(enabled=enabled, latActive=enabled, longActive=enabled),
    "selfdriveState": NS(enabled=enabled),
  }

  class SM(dict):
    seen = valid = dict.fromkeys(data, True)
    logMonoTime = {name: int((now - (60 if name in stale else 0)) * 1e9) for name in data}
  return SM(data), now


DRIVE = ("carState", "carControl", "selfdriveState")


@pytest.mark.parametrize("state,reason", [
  ({}, ""),
  ({"gear": "drive"}, "park_required"),
  ({"gear": "reverse"}, "park_required"),
  ({"v": 1.0}, "moving"),
  ({"enabled": True}, "controls_active"),
  ({"stale": DRIVE}, "vehicle_unavailable"),  # the ignition is on, but nothing says where the car is
  ({"started": False, "stale": DRIVE}, "vehicle_unavailable"),  # too hot to drive assisted, still on the road
  ({"started": False, "ignition": False, "stale": DRIVE}, ""),  # switched off
  ({"stale": (*DRIVE, "deviceState", "pandaStates")}, ""),  # the manager is gone: a restart repairs it
])
def test_restart_needs_a_stopped_car_in_park(state, reason):
  assert guard.restart_reason(*car(**state)) == reason


def test_update_needs_the_ignition_off():
  assert guard.ignition_off(*car(started=False, ignition=False, stale=DRIVE))
  assert not guard.ignition_off(*car())
  assert not guard.ignition_off(*car(started=False, stale=DRIVE))
  assert not guard.ignition_off(*car(started=False, ignition=False, stale=("deviceState",)))
  assert not guard.ignition_off(*car(started=False, ignition=False, stale=("pandaStates",)))
  assert not guard.ignition_off(*car(started=False, ignition=False, gear="drive"))


def test_note_for_the_power_timer_counts_once(tmp_path):
  path = tmp_path / "note"
  assert not guard.take_update_restart(path)
  guard.mark_update_restart(path)
  assert guard.take_update_restart(path) and not guard.take_update_restart(path)
