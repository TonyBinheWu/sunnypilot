"""Unit tests for the adapted nav/phone turn-signal logic (pure, no native builds).

Runnable with plain python:  python3 -m openpilot.selfdrive.car.tests.test_nav_signal
Also pytest-compatible (test_* functions, no fixtures).
"""
from pathlib import Path
from types import SimpleNamespace as NS

from openpilot.selfdrive.car import nav_signal as ns


def controller():
  return ns.NavSignalController()


def drive(c, now, maneuver, **kw):
  kw.setdefault("gear", "drive")
  kw.setdefault("lat_active", True)
  return c.update(now, maneuver=maneuver, **kw)


def test_100m_start_and_turn_kinds():
  c = controller()
  assert drive(c, 0., (150., "turn", "left")) == (None, None, None)
  source, side, request = drive(c, 1., (100., "turn", "left"))
  assert (source, side) == ("nav", "left") and request.startswith("nav:")
  assert drive(c, 2., (40., "turn", "left"))[1] == "left"
  # fork / off ramp / slight / sharp count; rotary, merge, uturn, straight do not
  for kind, modifier, side in (("fork", "slight right", "right"), ("off ramp", "right", "right"),
                               ("turn", "sharp left", "left"), ("end of road", "left", "left"), ("on ramp", "slight right", "right")):
    assert ns.maneuver_side(kind, modifier) == side
  for kind, modifier in (("rotary", "right"), ("roundabout", "left"), ("merge", "left"),
                         ("turn", "uturn"), ("turn", "straight")):
    assert ns.maneuver_side(kind, modifier) is None


def test_the_messages_it_is_told_with_exist():
  # customReservedRawData2 was missing in the schema: the first status raised and switched every signal of the route off
  root = Path(__file__).resolve().parents[3]
  schema = (root / "cereal" / "log.capnp").read_text(encoding="utf-8")
  card = (root / "selfdrive" / "car" / "card.py").read_text(encoding="utf-8")
  for name in ("customReservedRawData1", "customReservedRawData2"):
    assert f'new_message("{name}"' in card and f"    {name} @" in schema


def test_an_exit_is_signalled_earlier_at_speed():
  assert drive(controller(), 0., (310., "off ramp", "right"), v_ego=25.)[1] == "right"  # the exit lane of a motorway begins there
  assert drive(controller(), 0., (330., "off ramp", "right"), v_ego=25.)[1] is None
  assert drive(controller(), 0., (150., "fork", "right"), v_ego=14.)[1] is None  # on a ramp
  assert drive(controller(), 0., (110., "on ramp", "right"), v_ego=16.)[1] == "right"
  assert drive(controller(), 0., (130., "on ramp", "right"), v_ego=16.)[1] is None
  assert drive(controller(), 0., (390., "fork", "slight left"), v_ego=60.)[1] == "left"
  assert drive(controller(), 0., (110., "off ramp", "right"), v_ego=8.)[1] is None
  assert drive(controller(), 0., (110., "turn", "right"), v_ego=25.)[1] is None  # another street may come before it


def test_slowing_down_for_the_exit_keeps_the_lamp_on_and_it_ends_soon_after_it():
  c = controller()
  assert drive(c, 0., (280., "off ramp", "right"), v_ego=22.)[1] == "right"
  assert drive(c, 1., (262., "off ramp", "right"), v_ego=18.)[1] == "right"
  assert drive(c, 12., (-20., "off ramp", "right"), v_ego=16.)[1] == "right"
  assert drive(c, 13., (350., "turn", "left"), v_ego=15.)[1] == "right"
  assert drive(c, 15.6, (320., "turn", "left"), v_ego=14.)[1] is None


def test_a_lane_change_of_the_route_is_signalled_until_it_is_done():
  c = controller()
  far = (350., "off ramp", "right")
  assert drive(c, 0., far, v_ego=20.) == (None, None, None)
  source, side, request = drive(c, 1., far, v_ego=20., lane="right")
  assert (source, side) == ("nav", "right")
  # the exit itself comes into reach, the change ends, the exit is signalled on: one and the same signal
  assert drive(c, 3., (150., "off ramp", "right"), v_ego=20., lane="right") == (source, side, request)
  assert drive(c, 4., (120., "off ramp", "right"), v_ego=20.) == (source, side, request)
  c = controller()
  assert drive(c, 0., far, v_ego=20., lane="right")[1] == "right"
  assert drive(c, 1., far, v_ego=20.) == (None, None, None)
  # never without driving, never against the driver, and the next change is signalled again
  assert drive(c, 2., far, lane="right", lat_active=False)[1] is None
  assert drive(c, 3., far, lane="right", stalk_pressed=True, stalk_side="left")[1] is None
  assert drive(c, 4., far, lane="right")[1] is None
  drive(c, 5., far)
  assert drive(c, 6., far, lane="right")[1] == "right"


def test_without_the_switch_only_lane_changes_and_exits_are_signalled():
  c = controller()
  c.enabled = False
  assert drive(c, 0., (80., "turn", "left"))[1] is None and c.owns_route(0.) and c.status_dict()["auto"] == ["off"]
  assert drive(c, 1., (80., "turn", "left"), lane="left")[1] == "left"
  assert drive(controller(), 0., (80., "off ramp", "right"))[1] == "right"


def test_the_lever_before_an_exit_ends_it_for_that_exit():
  c = controller()
  assert drive(c, 0., (200., "off ramp", "right"), v_ego=25.)[1] == "right"
  drive(c, 1., (180., "off ramp", "right"), v_ego=25., stalk_pressed=True, stalk_side="left")
  assert drive(c, 3., (90., "off ramp", "right"), v_ego=25.)[1] is None


def test_through_turn_until_unwind_or_8s():
  c = controller()
  drive(c, 0., (80., "turn", "left"))
  drive(c, 5., (5., "turn", "left"), steering_deg=40.)
  # maneuver rolls over to the next one far away: keep signalling through the turn
  assert drive(c, 6., (400., "turn", "right"), steering_deg=40.)[1] == "left"
  assert drive(c, 7., (390., "turn", "right"), steering_deg=20.)[1] == "left"
  assert drive(c, 8., (380., "turn", "right"), steering_deg=10.) == (None, None, None)
  # 8 s cap when the wheel never unwinds
  c = controller()
  drive(c, 0., (80., "turn", "right"))
  drive(c, 5., (0., "turn", "right"), steering_deg=50.)
  assert drive(c, 6., (500., "continue", "straight"), steering_deg=50.)[1] == "right"
  assert drive(c, 13., (490., "continue", "straight"), steering_deg=50.)[1] == "right"
  assert drive(c, 14.1, (480., "continue", "straight"), steering_deg=50.) == (None, None, None)


def test_stalk_suppresses_that_maneuver_only():
  c = controller()
  drive(c, 0., (90., "turn", "left"))
  assert drive(c, 1., (80., "turn", "left"), stalk_pressed=True, stalk_side="right") == (None, None, None)
  assert drive(c, 3., (60., "turn", "left")) == (None, None, None)  # does not come back
  assert drive(c, 20., (90., "turn", "right"))[1] == "right"       # next maneuver signals again
  # a stalk press far before the turn does not suppress it
  c = controller()
  drive(c, 0., (300., "turn", "left"))
  drive(c, 1., (290., "turn", "left"), stalk_pressed=True, stalk_side="left")
  assert drive(c, 5., (90., "turn", "left"))[1] == "left"


def test_off_by_default():
  keys = (Path(__file__).resolve().parents[3] / "common" / "params_keys.h").read_text(encoding="utf-8")
  assert '{"Ev6NavSignal", {PERSISTENT, BOOL, "0"}}' in keys
  assert '{"Ev6NavSignalTest", {CLEAR_ON_MANAGER_START, INT, "0"}}' in keys
  assert '{"Ev6PhoneSignal", {CLEAR_ON_MANAGER_START, JSON}}' in keys


def test_phone_heartbeat_max_and_off():
  c = controller()
  c.phone.value = ns.parse_phone_value('{"side": "left", "id": 1, "time": 0.0}')
  assert drive(c, 0., None)[:2] == ("phone", "left")
  c.phone.value = ("left", 1, 2.0)  # heartbeat repeat, same press
  assert drive(c, 2., None)[:2] == ("phone", "left")
  assert drive(c, 5.1, None) == (None, None, None)  # >3 s silence
  c.phone.value = ("left", 1, 5.2)  # heartbeat resumes: same press does not restart
  assert drive(c, 5.2, None) == (None, None, None)
  # 60 s cap per press despite heartbeats
  c = controller()
  for t in range(0, 64, 2):
    c.phone.value = ("right", 7, float(t))
    side = drive(c, float(t), None)[1]
  assert side is None
  # off button and stalk cancel
  c = controller()
  c.phone.value = ("left", 1, 0.)
  drive(c, 0., None)
  c.phone.value = ("", 2, 1.)
  assert drive(c, 1., None) == (None, None, None)
  c.phone.value = ("right", 3, 2.)
  assert drive(c, 2., None)[:2] == ("phone", "right")
  assert drive(c, 3., None, stalk_pressed=True, stalk_side="left") == (None, None, None)
  # a phone press ends the nav signal for that maneuver; phone outranks nav
  c = controller()
  drive(c, 0., (80., "turn", "left"))
  c.phone.value = ("right", 1, 1.)
  assert drive(c, 1., (70., "turn", "left"))[:2] == ("phone", "right")
  c.phone.value = ("", 2, 2.)
  assert drive(c, 2., (60., "turn", "left")) == (None, None, None)


def test_mask_own_driver_and_hazards():
  mask = ns.LampMask()
  mask.ours("left", 0.)
  cs = NS(leftBlinker=True, rightBlinker=False, blinkerLamp=1)
  mask.update(cs, None, 0.1)
  assert cs.leftBlinker is False and cs.blinkerLamp == 0  # own lamp hidden
  cs = NS(leftBlinker=True, rightBlinker=True, blinkerLamp=1)
  mask.update(cs, None, 0.2)
  assert cs.leftBlinker and cs.rightBlinker  # hazards pass
  cs = NS(leftBlinker=False, rightBlinker=True, blinkerLamp=2)
  mask.update(cs, "right", 0.3)
  assert cs.rightBlinker is True and cs.leftBlinker is False  # driver side preserved, ours masked
  mask = ns.LampMask()
  mask.ours("left", 0.)
  cs = NS(leftBlinker=True, rightBlinker=False, blinkerLamp=1)
  mask.update(cs, "left", 0.1)
  assert cs.leftBlinker is True  # driver took the same side: visible
  mask = ns.LampMask()
  mask.ours("right", 0.)
  cs = NS(leftBlinker=False, rightBlinker=False, blinkerLamp=0)
  mask.update(cs, None, 0.1)
  mask.update(cs, None, 0.5)  # dark long enough: mask expires
  cs = NS(leftBlinker=False, rightBlinker=True, blinkerLamp=2)
  mask.update(cs, None, 1.0)
  assert cs.rightBlinker is True and mask.side is None  # dark expiry: lamps are the driver's again


def test_maneuver_extraction_and_freshness():
  inst = NS(allManeuvers=[NS(distance=10., type="depart", modifier="straight"),
                          NS(distance=80., type="turn", modifier="left")],
            maneuverDistance=999., maneuverType="turn", maneuverModifier="right")
  assert ns.extract_maneuver(inst) == (80., "turn", "left")
  # the list keeps what is behind us, on 2027-01-02 an exit after a ramp was not signalled for that reason
  ramp = NS(distance=-402., type="on ramp", modifier="slight right")
  inst = NS(allManeuvers=[ramp, NS(distance=230., type="fork", modifier="slight right")])
  assert ns.extract_maneuver(inst) == (230., "fork", "slight right")
  ramp.distance = -15.
  assert ns.extract_maneuver(inst)[1] == "on ramp"
  inst = NS(allManeuvers=[], maneuverDistance=50., maneuverType="off ramp", maneuverModifier="slight right")
  assert ns.extract_maneuver(inst) == (50., "off ramp", "slight right")
  class FakeSm(dict):
    pass
  sm = FakeSm(navInstructionCarrot=inst,
              navInstruction=NS(allManeuvers=[], maneuverDistance=20.,
                                maneuverType="turn", maneuverModifier="left"))
  sm.valid = {"navInstructionCarrot": True, "navInstruction": True}
  sm.alive = {"navInstructionCarrot": True, "navInstruction": True}
  sm.recv_time = {"navInstructionCarrot": 0., "navInstruction": 9.}
  # carrot stale -> native fallback; carrot fresh -> carrot preferred
  assert ns.pick_maneuver(sm, 10.) == (20., "turn", "left")
  sm.recv_time["navInstructionCarrot"] = 9.5
  assert ns.pick_maneuver(sm, 10.) == (50., "off ramp", "slight right")
  assert ns.active_lanes(sm, 10.) == ()
  sm["navInstructionCarrot"].lanes = [NS(active=False), NS(active=True)]
  assert ns.active_lanes(sm, 10.) == (False, True) and ns.active_lanes(sm, 30.) == ()


def test_no_lamp_give_up_and_max_hold():
  c = controller()
  _, _, request = drive(c, 0., (80., "turn", "left"))
  c.note_session("active", request, "left", "", 1.)
  assert drive(c, 3.6, (60., "turn", "left")) == (None, None, None)  # no light in 2.5 s
  assert c.failures == 1 and not c.given_up
  c.note_session("idle", None, None, "", 4.)
  _, _, request = drive(c, 10., (80., "turn", "right"))
  c.note_session("active", request, "right", "", 11.)
  drive(c, 13.6, (60., "turn", "right"))
  assert c.given_up  # second time: off for this drive
  assert drive(c, 20., (80., "turn", "left")) == (None, None, None)
  # lit lamp resets the no-lamp path; 300 s hold cap ends it
  c = controller()
  _, _, request = drive(c, 0., (80., "turn", "left"))
  c.note_session("active", request, "left", "", 1.)
  c.observe_lamps(True, False)
  assert c.showing() == "left"
  assert drive(c, 100., (10., "turn", "left"))[1] == "left"
  assert drive(c, 301.1, (10., "turn", "left")) == (None, None, None)


def test_showing_and_status():
  c = controller()
  _, _, request = drive(c, 0., (150., "turn", "left"))
  assert c.status_dict()["auto"] == ["wait", "left", 50]
  _, _, request = drive(c, 1., (90., "turn", "left"))
  assert c.showing() == ""  # not lit yet
  c.note_session("active", request, "left", "", 2.)
  c.observe_lamps(True, False)
  status = c.status_dict()
  assert c.showing() == "left"
  assert status["on"] == "left" and status["by"] == "nav" and status["lamps"] == [1, 0]
  assert status["driver"] == ""  # ours, not the driver's


def test_route_go_ahead():
  maneuver = (25., "turn", "left")
  assert ns.route_go_ahead("left", 0.1, maneuver, 5., True, False, None) == "left"
  assert ns.route_go_ahead("left", 0.1, (40., "turn", "left"), 5., True, False, None) is None  # too far
  assert ns.route_go_ahead("left", 0.1, maneuver, 9., True, False, None) is None              # >=32 km/h
  assert ns.route_go_ahead("left", 0.1, maneuver, 5., False, False, None) is None             # no latActive
  assert ns.route_go_ahead("left", 0.1, maneuver, 5., True, True, None) is None               # driver blinker
  assert ns.route_go_ahead("left", 0.6, maneuver, 5., True, False, None) is None              # stale lit
  assert ns.route_go_ahead("right", 0.1, maneuver, 5., True, False, None) is None             # wrong side
  assert ns.route_go_ahead("left", 0.1, (20., "fork", "left"), 5., True, False, None) is None  # no lane change
  # latched through the turn (maneuver rolls over) until the signal goes off or speed rises
  assert ns.route_go_ahead("left", 0.1, (300., "turn", "right"), 5., True, False, "left") == "left"
  assert ns.route_go_ahead("", 0.1, maneuver, 5., True, False, "left") is None
  assert ns.route_go_ahead("left", 0.1, maneuver, 12., True, False, "left") is None


def test_a_long_signal_of_ours_never_turns_into_the_drivers():
  mask = ns.LampMask()
  for step in range(6100):  # 61 s, longer than the longest press
    now = step / 100
    lit = step % 80 < 40
    cs = NS(leftBlinker=lit, rightBlinker=False, blinkerLamp=int(lit))
    mask.update(cs, None, now)
    mask.ours("left", now)
    assert step == 0 or not cs.leftBlinker


if __name__ == "__main__":
  tests = [(name, fn) for name, fn in sorted(globals().items()) if name.startswith("test_")]
  for name, fn in tests:
    fn()
    print(f"PASS {name}")
  print(f"{len(tests)} passed")


def test_an_obstacle_beside_the_parking_sensors_is_no_failure():
  c = controller()
  for i in range(4):
    c.note_session("active", f"nav-{i}", "left", "", i)
    c.note_session("restore_stock", f"nav-{i}", "left", "near_object", i + .5)
  assert c.failures == 0 and not c.given_up
