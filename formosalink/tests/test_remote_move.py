"""The rehearsal of moving the car by phone: what stops it, who may try, and that nothing can reach the car."""
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.sunnypilot.formosalink import remote_move
from openpilot.sunnypilot.formosalink.remote_move import FARTHEST, GAP, IDLE, MAX_AGE, SPEED, STEP, TRIES, PinStore, Rehearsal, radar_objects
from openpilot.sunnypilot.formosalink.remote_move_protocol import MAX_OBJECTS, validate_request, validate_status

CLEAR = (0,) * 6


class Phone:
  """Holds and lets go like the page, with the time in the test's hand."""
  def __init__(self, folder):
    self.pins = PinStore(folder)
    self.pins.set("204815")
    self.car, self.now, self.zones, self.still = Rehearsal(self.pins), 100., CLEAR, True
    self.press = self.seq = 0
    self.look()

  def look(self):
    self.car.step(self.now, self.zones and list(self.zones), True, self.still)
    self.seen = self.car.status(self.now, None)
    return self.seen

  def pin(self, pin="204815"):
    self.car.message(self.now, {"type": "pin", "pin": pin})
    return self.look()

  def hold(self, way="forward", tick=None):
    self.seq += 1
    self.car.message(self.now, {"type": "hold", "press": self.press, "seq": self.seq, "tick": tick or self.seen["tick"], "way": way})
    return self.look()

  def keep(self, seconds, way="forward"):
    for _ in range(round(seconds / STEP)):
      self.now += STEP
      self.hold(way)
    return self.seen

  def begin(self, way="forward"):
    self.press += 1
    return self.hold(way)

  def wait(self, seconds):
    for _ in range(round(seconds / STEP)):
      self.now += STEP
      self.look()
    return self.seen


@pytest.fixture
def phone(tmp_path):
  return Phone(tmp_path)


@pytest.fixture
def open_phone(phone):
  assert phone.pin()["state"] == "ready"
  return phone


def test_nothing_without_the_pin(phone):
  assert phone.begin()["state"] == "locked" and phone.seen["token"] is None and phone.car.press is None
  assert phone.pin("000000")["tries"] == TRIES - 1


def test_five_wrong_pins_lock_until_a_new_one_is_set_in_the_car(phone, tmp_path):
  for _ in range(TRIES):
    phone.pin("111111")
  assert phone.seen["state"] == "blocked" and phone.pin()["state"] == "blocked"
  assert Rehearsal(PinStore(tmp_path)).pins.left() == 0  # also after a restart
  phone.pins.set("918273")
  assert phone.pin("918273")["state"] == "ready"


def test_the_pin_is_not_stored_as_text(phone, tmp_path):
  assert all("204815" not in p.read_text() for p in tmp_path.iterdir())
  for easy in ("123456", "777777", "12345", "abcdef", None):
    with pytest.raises(ValueError):
      phone.pins.set(easy)


def test_moves_only_while_held(open_phone):
  p = open_phone
  assert p.begin()["state"] == "moving" and p.keep(2)["moved"] == pytest.approx(2 * SPEED, abs=.1)
  p.car.message(p.now, {"type": "release", "press": p.press})
  assert (p.look()["state"], p.seen["reason"]) == ("stopped", "released")
  assert p.keep(1)["state"] == "stopped"  # the same press does not go on


@pytest.mark.parametrize("way", ("forward", "back"))
def test_silence_stops_within_the_gap_and_takes_a_new_press(open_phone, way):
  p = open_phone
  p.begin(way)
  p.keep(1, way)
  last = p.now
  while p.wait(STEP)["state"] == "moving":
    assert p.now - last <= GAP + STEP + 1e-6
  assert p.seen["reason"] == "lost" and p.now - last <= GAP + STEP + 1e-6
  assert p.keep(1, way)["state"] == "stopped"
  assert p.begin(way)["state"] == "moving"


def test_messages_stuck_on_the_way_do_not_count_when_they_arrive_together(open_phone):
  p = open_phone
  p.begin()
  p.keep(.5)
  tick = p.seen["tick"]
  p.now += 2  # nothing was even looked at in between
  for _ in range(20):
    p.hold(tick=tick)
  assert p.seen["state"] == "stopped" and p.seen["reason"] == "lost"
  p.press += 1
  assert p.hold(tick=tick)["reason"] == "slow" and p.car.press is None


def test_a_connection_that_is_always_late_never_begins(open_phone):
  p = open_phone
  p.press += 1
  for _ in range(40):
    tick = p.seen["tick"]
    p.now += MAX_AGE + .05
    p.hold(tick=tick)
    assert p.seen["state"] != "moving"


def test_repeated_and_reordered_messages_are_dropped(open_phone):
  p = open_phone
  p.begin()
  old = {"type": "hold", "press": p.press, "seq": p.seq, "tick": p.seen["tick"], "way": "forward"}
  for _ in range(20):
    p.now += STEP
    p.car.message(p.now, old)
    p.look()
  assert p.seen["reason"] == "lost"


def test_too_close_stops_and_leaves_the_other_way(open_phone):
  p = open_phone
  p.begin()
  p.keep(.5)
  p.zones = (0, 1, 3, 0, 0, 0)
  assert p.hold()["reason"] == "close" and p.seen["near"] == [2] and p.seen["blocked"] == {"forward": "close", "back": None}
  assert p.begin()["state"] == "stopped" and p.begin("back")["state"] == "moving"


@pytest.mark.parametrize("zones", [(2, 2, 2, 3, 3, 3)])
def test_only_the_zones_of_the_way_count(open_phone, zones):
  open_phone.zones = zones
  assert open_phone.begin()["state"] == "moving"


def test_without_sensors_nothing_moves_and_it_is_not_called_free(open_phone):
  p = open_phone
  p.zones = None
  p.look()
  assert p.begin()["reason"] == "sensors" and p.seen["zones"] is None and set(p.seen["blocked"].values()) == {"sensors"}
  p.zones = CLEAR
  p.look()
  p.begin()
  p.zones = None
  assert p.hold()["reason"] == "sensors"


def test_a_moving_car_or_an_unknown_car(open_phone):
  p = open_phone
  p.still = False
  p.look()
  assert p.begin()["reason"] == "driving"
  p.car.step(p.now, None, False, True)
  assert p.car.blocked("back") == "unsupported"


def test_at_most_ten_meters_in_one_press(open_phone):
  p = open_phone
  p.begin()
  assert p.keep(FARTHEST / SPEED - .5)["state"] == "moving"
  assert p.keep(1)["reason"] == "limit" and p.seen["moved"] == FARTHEST


def test_changing_the_way_within_a_press_stops(open_phone):
  p = open_phone
  p.begin()
  assert p.hold("back")["state"] == "stopped"


def test_locks_after_five_minutes_and_says_what_was_measured(open_phone):
  p = open_phone
  p.begin()
  p.keep(1)
  p.wait(1)
  p.now += IDLE
  assert p.look()["state"] == "locked" and p.begin()["state"] == "locked"
  result = p.seen["result"]
  assert result["presses"] == 1 and result["lost"] == 1 and GAP * 1000 <= result["noticed"] <= (GAP + 2 * STEP) * 1000


def test_reconnecting_needs_the_token_and_a_new_press(open_phone):
  p = open_phone
  token = p.seen["token"]
  p.begin()
  p.car.gone(p.now)
  seen = p.look()
  assert seen["state"] == "locked" and seen["token"] is None and seen["reason"] is None
  assert p.hold()["state"] == "locked"
  p.car.message(p.now, {"type": "resume", "token": "0" * 32})
  assert p.look()["state"] == "locked"
  p.car.message(p.now, {"type": "resume", "token": token})
  assert p.look()["reason"] == "lost" and p.keep(.5)["state"] == "stopped" and p.begin()["state"] == "moving"


def test_a_new_pin_ends_the_session(open_phone):
  open_phone.pins.set("918273")
  open_phone.car.pin_changed(open_phone.now)
  assert open_phone.look()["state"] == "locked"


def test_radar_is_only_drawn(open_phone):
  def point(d, y, motion="stands"):
    return SimpleNamespace(dRel=d, yRel=y, motion=motion)
  errors = SimpleNamespace(canError=False, wrongConfig=False, radarFault=False, radarUnavailableTemporary=False)
  tracks = SimpleNamespace(errors=errors, hasDisplayData=True, displayPoints=[point(3, 1, "ahead"), point(50, 0), point(float("nan"), 0), point(-2, 0)], points=[], standing=[point(-6, -2)])
  assert radar_objects(tracks) == [[3, -1, 1], [-6, 2, 0]]
  tracks.standing = [point(-10 + i / 10, 5) for i in range(100)]
  assert len(radar_objects(tracks)) == MAX_OBJECTS
  errors.canError = True
  assert radar_objects(tracks) is None
  open_phone.begin()
  assert validate_status(open_phone.car.status(open_phone.now, [[.1, 0., 1]]))["state"] == "moving"


@pytest.mark.parametrize("value", [None, {}, {"type": "go"}, {"type": "pin", "pin": "12"}, {"type": "pin", "pin": 123456}, {"type": "hold", "press": 1, "seq": 1, "tick": 1, "way": "left"},
                                   {"type": "hold", "press": True, "seq": 1, "tick": 1, "way": "back"}, {"type": "lock", "speed": 9}, {"type": "resume", "token": "x"}])
def test_other_messages_are_refused(value):
  with pytest.raises(ValueError):
    validate_request(value)


def test_nothing_here_can_reach_the_car():
  source = Path(remote_move.__file__).read_text(encoding="utf-8")
  assert not re.search(r"PubMaster|pub_sock|sendcan|new_message|\bput(_bool|_nonblocking)?\(|from panda|import panda|boardd|carControl|CarController", source)
