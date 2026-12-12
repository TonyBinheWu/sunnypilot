from types import SimpleNamespace

import pytest

from openpilot.tools.sim.turn_memory import Observer, replay


@pytest.mark.parametrize("side", ["left", "right"])
@pytest.mark.parametrize("ticks", [84, 160, 200, 239, 240, 260])
def test_wait_requires_new_request(side, ticks):
  observer = Observer()
  assert observer.update(0, side, side) == "confirmed"
  for j in range(1, ticks):
    assert observer.update(j / 20, side, side, blocked=True) == ("blocked" if j < 240 else "cleared" if j == 240 else "empty")
  assert observer.update(ticks / 20, side) == ("pending" if ticks < 240 else "cleared" if ticks == 240 else "empty")
  assert observer.update((ticks + 1) / 20, side, side) == ("confirmed" if ticks < 239 else "cleared" if ticks == 239 else "empty")


@pytest.mark.parametrize("cause", [{"driver": True}, {"enabled": False}, {"fresh": False}, {"completed": True}, {"changed_route": True}, {"request": "right"}])
def test_cancel_requires_indicator_reset(cause):
  observer = Observer()
  observer.update(0, "left", "left")
  assert observer.update(.05, "left", **cause) == "cleared"
  assert observer.update(.10, "left", "left") == "empty"
  observer.update(.15, "")
  assert observer.update(.20, "right", "right") == "confirmed"


@pytest.mark.parametrize(("t", "lamp"), [(.3, "left"), (.05, "both"), (.05, "right"), (.05, ""), (0., "left"), (-1., "left")])
def test_discontinuity_or_lamp_change(t, lamp):
  observer = Observer()
  observer.update(0, "left", "left")
  observer.update(t, lamp)
  assert not observer.side


def test_blocked_start():
  observer = Observer()
  assert observer.update(0, "right", "right", blocked=True) == "empty"
  assert observer.update(.05, "right") == "empty"


def test_replay_stale_radar_and_held_lamp():
  def msg(name, ns, **fields):
    return SimpleNamespace(which=lambda: name, logMonoTime=ns, valid=True, **{name: SimpleNamespace(**fields)})

  def frame(ns, lamp=True, radar=True):
    if radar:
      lead = SimpleNamespace(status=False)
      yield msg("radarState", ns, leadLeft=lead, leadRight=lead, leadsLeft=[], leadsRight=[])
    yield msg("carState", ns, vEgo=1., canValid=True, leftBlinker=False, rightBlinker=lamp, steeringPressed=False,
              leftBlindspot=False, rightBlindspot=False)
    yield msg("carControl", ns, latActive=True)
    yield msg("modelV2", ns, meta=SimpleNamespace(desire="turnRight", desireState=[0., .1, .9]), action=SimpleNamespace(desiredCurvature=.01))

  messages = [m for i in range(20) for m in frame(i * 50_000_000, lamp=i != 18, radar=i not in range(5, 11))]
  rows = list(replay(messages))
  assert rows[4][1:3] == ("confirmed", "right")
  assert rows[4][7] == .9
  assert [r[1] for r in rows[10:]] == ["unavailable", *(["empty"] * 8), "confirmed"]
