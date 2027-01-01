from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import log
from opendbc.can import CANPacker, CANParser
from opendbc.car import structs
from opendbc.car.hyundai import hyundaicanfd as fd
from opendbc.car.hyundai.cluster_indicators import executing_indicators
from opendbc.car.hyundai.cluster_radar import EV6ClusterCorners, EV6DisplayCorner180
from opendbc.car.hyundai.tests.test_ev6_cluster_radar import STAMP, lanes, sample


class Messages(dict):
  pass


def driving():
  cs = structs.CarState(canValid=True, gearShifter="drive", vEgo=20.)
  cc = structs.CarControl(enabled=True, latActive=True, longActive=True)
  cc.actuators.longControlState = "pid"
  md = lanes()
  md.meta.laneChangeState, md.meta.laneChangeDirection = "laneChangeStarting", "left"
  plan = log.LongitudinalPlan.new_message(modelMonoTime=STAMP, speedConstraint="mapCurve", longitudinalPlanSource="cruise")
  sm = Messages(carControl=cc, modelV2=md, longitudinalPlan=plan,
                pandaStates=[log.PandaState.new_message(controlsAllowed=True, safetyModel="hyundaiCanfd")])
  sm.valid, sm.alive, sm.logMonoTime = dict.fromkeys(sm, True), dict.fromkeys(sm, True), dict.fromkeys(sm, STAMP)
  return sm, cs, cc


@pytest.mark.parametrize("phase", ["off", "preLaneChange", "laneChangeStarting", "laneChangeFinishing"])
@pytest.mark.parametrize("side,direction", [("left", 3), ("right", 4)])
@pytest.mark.parametrize("source,active", [("cruise", False), ("mapCurve", True), ("speedLimit", True),
                                          ("carrot/route", True), ("lead0", False), ("hkgCurve", False)])
def test_selected_maneuver_and_navigation_only(phase, side, direction, source, active):
  sm, cs, cc = driving()
  sm["modelV2"].meta.laneChangeState, sm["modelV2"].meta.laneChangeDirection = phase, side
  sm["longitudinalPlan"].speedConstraint = source
  assert executing_indicators(sm, cs, cc, STAMP) == (direction if phase in ("laneChangeStarting", "laneChangeFinishing") else 0, active)


@pytest.mark.parametrize("case,expected", [
  ("override", (3, False)), ("gas", (0, False)), ("brake", (0, False)), ("fault", (0, True)), ("takeover", (0, True)),
  ("plan_source", (3, False)), ("stop", (3, False)), ("no_long", (3, False)), ("no_lat", (0, True)), ("blocked", (0, True)),
  ("cancel", (0, False)), ("bad_can", (0, False)), ("no_panda", (0, False)), ("stale_control", (0, False)),
  ("stale_plan", (3, False)), ("stale_model", (0, True)), ("stale_plan_model", (3, False)), ("future_panda", (0, False)),
  ("invalid_panda_rx", (0, False)), ("nonfinite_speed", (0, False)), ("trailer", (0, True)), ("hazards", (0, True)),
])
def test_status_veto(case, expected):
  sm, cs, cc = driving()
  if case == "override": cc.cruiseControl.override = True
  if case == "gas": cs.gasPressed = True
  if case == "brake": cs.brakePressed = True
  if case == "fault": cs.steerFaultTemporary = True
  if case == "takeover": cs.steeringPressed = True
  if case == "trailer": cs.trailerConnected = True
  if case == "hazards": cs.leftBlinker = cs.rightBlinker = True
  if case == "plan_source": sm["longitudinalPlan"].longitudinalPlanSource = "e2e"
  if case == "stop": sm["longitudinalPlan"].shouldStop = True
  if case == "no_long": cc.longActive = False
  if case == "no_lat": cc.latActive = False
  if case == "blocked": cs.leftBlindspot = True
  if case == "cancel": cs.cruiseCancelState = True
  if case == "bad_can": cs.canTimeout = True
  if case == "no_panda": sm["pandaStates"][0].controlsAllowed = False
  if case == "stale_control": sm.logMonoTime["carControl"] -= 150_000_001
  if case == "stale_plan": sm.logMonoTime["longitudinalPlan"] -= 250_000_001
  if case == "stale_model": sm["modelV2"].timestampEof -= 250_000_001
  if case == "stale_plan_model": sm["longitudinalPlan"].modelMonoTime -= 250_000_001
  if case == "future_panda": sm.logMonoTime["pandaStates"] += 1
  if case == "invalid_panda_rx": sm["pandaStates"][0].safetyRxChecksInvalid = True
  if case == "nonfinite_speed": cs.vEgo = float("inf")
  assert executing_indicators(sm, cs, cc, STAMP) == expected


@pytest.mark.parametrize("pcm,stock_enabled,driver_cancel,expected", [(False, True, False, 3), (False, True, True, 0),
                                                                   (True, True, False, 0), (False, False, False, 0)])
def test_stock_cruise_cancel_during_openpilot_engagement(pcm, stock_enabled, driver_cancel, expected):
  sm, cs, cc = driving()
  cc.cruiseControl.cancel = True
  cs.cruiseState.enabled, cs.cruiseCancelState = stock_enabled, driver_cancel
  assert executing_indicators(sm, cs, cc, STAMP, pcm_cruise=pcm) == (expected, False)


def test_only_the_panda_connected_to_the_display_bus_authorizes_feedback():
  sm, cs, cc = driving()
  assert executing_indicators(sm, cs, cc, STAMP, 1) == (0, False)
  sm["pandaStates"].append(log.PandaState.new_message(controlsAllowed=False, safetyModel="hyundaiCanfd"))
  assert executing_indicators(sm, cs, cc, STAMP, 1) == (0, False)
  sm["pandaStates"][1].controlsAllowed = True
  assert executing_indicators(sm, cs, cc, STAMP, 1) == (3, True)


@pytest.mark.parametrize("state,age,blocked", [("never", 0, False), ("off", 0, True), ("off", 999_999_999, True),
                                              ("off", 1_000_000_000, False), ("fault", 2_000_000_000, True)])
def test_packed_fallback_only_after_loss(state, age, blocked):
  dbc = "hyundai_canfd_generated"
  parser = CANParser(dbc, [("ADRV_0x1ea", 20), ("SCC_CONTROL", 50)], 1)
  p = CANPacker(dbc)
  if state != "never":
    parser.update([STAMP, [p.make_can_msg("ADRV_0x1ea", 1, {"HDA_MODE2": 5 if state == "fault" else 0}),
                           p.make_can_msg("SCC_CONTROL", 1, {"NSCCOnOff": 2, "NSCCOper": 3 if state == "fault" else 0})]])
  _, cs, cc = driving()
  cs.cruiseState.available = True
  car = NS(cp=parser, out=cs, softHoldActive=0)

  def packets(active):
    packer = CANPacker(dbc)
    lane, = fd._ev6_three_lane_message(packer, 1, parser, STAMP+age, None, changing=3 if active else 0)
    scc, _ = fd.create_acc_control(packer, NS(ECAN=1), True, 0., .1, False, False, 72., cc.hudControl,
                                   1., 1., car, ev6_display=True, now_nanos=STAMP+age, nav_lamp=2 if active else 0)
    decoder = CANParser(dbc, [("ADRV_0x1ea", 20), ("SCC_CONTROL", 50)], 1)
    assert decoder.update([STAMP+age, [lane, scc]]) == {0x1ea, 0x1a0}
    return [dict(decoder.vl[name]) for name in ("ADRV_0x1ea", "SCC_CONTROL")]
  baseline = packets(False)
  updated = packets(True)
  if not blocked:
    baseline[0].update(LANE_CHANGING=3)
    baseline[1].update(NSCCOper=2, NSCCOnOff=2)
  for old, new in zip(baseline, updated, strict=True):
    del old["CHECKSUM"], new["CHECKSUM"]
    assert new == old


@pytest.mark.parametrize("setting,expected", [(0, 2), (1, 0), (2, 2), (3, 0)])
def test_nav_after_loss_and_immediate_stock_recovery(setting, expected):
  dbc = "hyundai_canfd_generated"
  parser = CANParser(dbc, [("SCC_CONTROL", 50)], 1)
  rx, tx = CANPacker(dbc), CANPacker(dbc)
  _, cs, cc = driving()
  cs.cruiseState.available = True
  car = NS(cp=parser, out=cs, softHoldActive=0)
  now = STAMP + 1_000_000_000

  def status(stopping=False):
    packet, _ = fd.create_acc_control(tx, NS(ECAN=1), True, 0., .1, stopping, False, 72., cc.hudControl, 1., 1.,
                                      car, ev6_display=True, now_nanos=now, nav_lamp=2)
    decoder = CANParser(dbc, [("SCC_CONTROL", 50)], 1)
    assert decoder.update([now, [packet]]) == {0x1a0}
    return decoder.vl["SCC_CONTROL"]["NSCCOper"]

  assert parser.update([STAMP, [rx.make_can_msg("SCC_CONTROL", 1, {"NSCCOnOff": setting})]]) == {0x1a0}
  assert status() == expected
  assert status(stopping=True) == 0
  assert parser.update([now, [rx.make_can_msg("SCC_CONTROL", 1, {"NSCCOnOff": 2, "NSCCOper": 1})]]) == {0x1a0}
  assert status() == 1


@pytest.mark.parametrize("side,changing", [("left", 3), ("right", 4)])
def test_animation_stops_and_yields_to_returning_oem(side, changing):
  name = "ADRV_0x1ea"
  dbc = "hyundai_canfd_generated"
  stock, display = (CANParser(dbc, [(name, 20)], 1) for _ in range(2))
  rx, tx = CANPacker(dbc), CANPacker(dbc)
  sm, cs, cc = driving()
  sm["modelV2"].meta.laneChangeDirection = side
  now = STAMP

  def shown(phase):
    sm.logMonoTime.update(dict.fromkeys(sm, now))
    model = sm["modelV2"]
    model.timestampEof, model.meta.laneChangeState = now, phase
    direction, _ = executing_indicators(sm, cs, cc, now)
    packet, = fd._ev6_three_lane_message(tx, 1, stock, now, None, changing=direction)
    assert display.update([now, [packet]]) == {0x1ea}
    return tuple(display.vl[name][key] for key in ("LANE_CHANGING", "HDA_MODE2", "LEFT_BLINK_HOLD", "RIGHT_BLINK_HOLD"))

  for phase, direction in (("preLaneChange", 0), ("laneChangeStarting", changing), ("laneChangeFinishing", changing), ("off", 0)):
    assert shown(phase) == (direction, 0, 0, 0)
    now += 50_000_000
  assert shown("laneChangeStarting") == (changing, 0, 0, 0)
  # An OEM cancellation on the next tick takes priority, even if openpilot is still changing.
  now += 50_000_000
  assert stock.update([now, [rx.make_can_msg(name, 1, {"HDA_MODE2": 4, "AUTOLANECHANGE_MSG": 11})]]) == {0x1ea}
  assert shown("laneChangeStarting") == (0, 4, 0, 0)
  now += 1_000_000_000
  assert shown("laneChangeStarting") == (0, 0, 0, 0)


@pytest.mark.parametrize("mode,oem,message,expected", [(0, 0, 0, 3), (2, 4, 0, 4), (1, 2, 0, 2), (3, 0, 0, 0),
                                                       (4, 0, 0, 0), (5, 0, 0, 0), (7, 0, 0, 0), (2, 0, 11, 0)])
def test_camera_animation_preserves_oem_states_and_requires_fresh_input(mode, oem, message, expected):
  name, dbc = "ADRV_0x1ea", "hyundai_canfd_generated"
  camera, display = CANParser(dbc, [(name, 20)], 2), CANParser(dbc, [(name, 20)], 0)
  packer = CANPacker(dbc)
  stock = {"HDA_MODE2": mode, "LANE_CHANGING": oem, "AUTOLANECHANGE_MSG": message}
  assert camera.update([STAMP, [packer.make_can_msg(name, 2, stock)]]) == {0x1ea}
  output = fd._ev6_three_lane_message(packer, 0, camera, STAMP, None, camera=True, changing=3)
  assert display.update([STAMP, output]) == {0x1ea}
  assert {key: display.vl[name][key] for key in stock} == {**stock, "LANE_CHANGING": expected}
  assert not fd._ev6_three_lane_message(packer, 0, camera, STAMP+150_000_001, None, camera=True, changing=3)


def test_lateral_only_geometry_ends_on_stale_phase_or_driver_cancellation():
  sm, state, cc = driving()
  cc.enabled = cc.longActive = False
  model = sm["modelV2"]
  cs = NS(out=state, modelV2=model, ev6_lane_camera=object(), trailer_connected=False)
  assert fd.ev6_lane_camera(cs, cc, 0, STAMP) is cs.ev6_lane_camera
  assert fd.ev6_lane_camera(cs, cc, 0, STAMP + 250_000_001) is None
  state.cruiseCancelState = True
  assert fd.ev6_lane_camera(cs, cc, 0, STAMP) is None
  state.cruiseCancelState = False
  model.meta.laneChangeState = "off"
  assert fd.ev6_lane_camera(cs, cc, 0, STAMP) is None
  state.rightBlinker = True
  assert fd.ev6_lane_camera(cs, cc, 0, STAMP) is cs.ev6_lane_camera
  state.rightBlindspot = True
  assert fd.ev6_lane_camera(cs, cc, 0, STAMP) is None


def scan(bus, counter, x):
  packer = CANPacker("hyundai_canfd_corner_radar_180_generated")
  frames = []
  for addr in range(0x180, 0x185):
    fields = {}
    if addr == 0x180:
      for slot, y in ((1, -3.5), (2, 3.5)):
        prefix = f"SLOT{slot}_"
        fields.update({prefix + k: v for k, v in dict(QUAL_LEVEL=35, AGE=16, OBJECT_ID=slot, REL_POS_X=x,
                                                      REL_POS_Y=y, REL_VEL_X=1.).items()})
    _, data, _ = packer.make_can_msg(addr, bus, fields)
    wire = bytearray(data)
    wire[2] = counter
    wire[:2] = fd.hkg_can_fd_checksum(addr, None, wire).to_bytes(2, "little")
    frames.append((addr, bytes(wire), bus))
  return frames


@pytest.mark.parametrize("source,display_only,y,side", [("corner180", False, 3.5, "LF"), ("corner235", True, -3.5, "RF")])
def test_mode0_live_corners_follow_physical_scan_clock(source, display_only, y, side):
  packer = CANPacker("hyundai_canfd_generated")
  parser = CANParser("hyundai_canfd_generated", [("ADRV_0x1ea", 20)], 1)
  decoder = CANParser("hyundai_canfd_generated", [("ADRV_0x1ea", 20)], 1)
  corners = EV6ClusterCorners()
  # Two publications of one scan must not qualify. Later repeats must not renew it.
  for time_ms, scan_ms, visible in [(0, 0, False), (20, 0, False), (50, 40, True), (180, 40, True),
                                    (191, 40, False), (200, None, False), (230, None, False)]:
    now = STAMP + time_ms * 1_000_000
    event = sample(now, radarSource=source, yRel=y)
    event.liveTracks.cornerScanMonoTime = STAMP + scan_ms * 1_000_000 if scan_ms is not None else 0
    if display_only:
      event.liveTracks.hasDisplayData = True
      event.liveTracks.displayPoints = [event.liveTracks.points[0].to_dict()]
      event.liveTracks.points[0].yRel = -y
    corners.update(event, lanes(now), now)
    frame, = fd._ev6_three_lane_message(packer, 1, parser, now, corners)
    assert decoder.update([now, [frame]]) == {0x1ea}
    fields = decoder.vl["ADRV_0x1ea"]
    occupied = [s for s in ("LF", "RF", "LR", "RR") if fields[f"{s}_DETECT"]]
    assert occupied == ([side] if visible else [])
    if visible:
      assert fields[f"{side}_DETECT_DISTANCE"] == pytest.approx(10.)
      assert fields[f"{side}_DETECT_LATERAL"] == pytest.approx(abs(y))


def test_mode0_legacy_publication_leaves_physical_corner_scan_available():
  live = EV6ClusterCorners()
  reader = EV6DisplayCorner180((0, 1, 2), live)
  sm, cs, _ = driving()
  for i in range(2):
    now = STAMP + i * 30_000_000
    model = sm["modelV2"]
    model.timestampEof = now
    event = sample(now, dRel=45.)
    event.liveTracks.cornerScanMonoTime = 0
    live.update(event, model, now)
    reader.update([(now, scan(1, i, 12.))], model, cs, now)
  fields = {}
  live.fill(fields, now)
  assert not fields
  reader.fill(fields, now)
  assert fields["LF_DETECT_DISTANCE"] == fields["RF_DETECT_DISTANCE"] == 12.


@pytest.mark.parametrize('case', ['radarFault', 'invalid', 'empty', 'before-scan', 'future-publication'])
def test_mode0_repeated_invalid_scan_clears_confirmed_object(case):
  corners = EV6ClusterCorners()
  for now in (STAMP, STAMP + 30_000_000):
    corners.update(sample(now), lanes(now), now)
  fields = {}
  corners.fill(fields, now)
  assert fields["LF_DETECT"]
  repeated = sample(now)
  repeated.liveTracks.errors.radarFault = case == 'radarFault'
  repeated.valid = case != 'invalid'
  if case == 'empty':
    repeated.liveTracks.hasDisplayData = True
    repeated.liveTracks.displayPoints = []
  if case == 'before-scan':
    repeated.logMonoTime = now - 1
  if case == 'future-publication':
    repeated.logMonoTime = now + 1
  corners.update(repeated, lanes(now), now)
  fields = {}
  corners.fill(fields, now)
  assert not fields


@pytest.mark.parametrize("bus", [0, 1, 2, 129])
@pytest.mark.parametrize("case", ["good", "loss", "crc", "mixed", "repeat", "gap", "clipped", "split_bus"])
def test_two_physical_neighbors_only_on_coherent_scans(bus, case):
  reader = EV6DisplayCorner180((0, 1, 2), EV6ClusterCorners())
  sm, cs, _ = driving()
  for i in range(2):
    frames = scan(bus, [255, 0][i] if case not in ("repeat", "gap") else [4, 4 if case == "repeat" else 6][i],
                  0 if case == "clipped" else 12. + i)
    if case == "loss": frames.pop()
    if case == "crc": frames[-1] = (0x184, b"\x00"*32, bus)
    if case == "mixed": frames[-1] = scan(bus, 14, 12.)[-1]
    if case == "split_bus": frames[-1] = (0x184, frames[-1][1], (bus+1) % 3)
    now = STAMP + i * 30_000_000
    reader.update([(now, frames)], sm["modelV2"], cs, now)
  values = {}
  reader.fill(values, now)
  if case == "good" and bus < 3:
    assert values == pytest.approx({f"{side}_{suffix}": v for side in ("RF", "LF") for suffix, v in
                                    (("DETECT", 1), ("DETECT_DISTANCE", 13.), ("DETECT_LATERAL", 3.5))})
  else:
    assert not values
  expired = {}
  reader.fill(expired, now + 150_000_001)
  assert not expired


def test_bus_change_requires_new_continuity_and_one_physical_source():
  reader = EV6DisplayCorner180((0, 1, 2), EV6ClusterCorners())
  sm, cs, _ = driving()
  for offset_ms, bus, seq, occupied in [(0, 1, 3, False), (30, 1, 4, True), (31, 2, 5, True),
                                        (140, 2, 6, False), (170, 2, 7, True)]:
    t = STAMP + offset_ms * 1_000_000
    sm["modelV2"].timestampEof = t
    reader.update([(t, scan(bus, seq, 10. if bus == 1 else 14.))], sm["modelV2"], cs, t)
    fields = {}
    reader.fill(fields, t)
    assert bool(fields) == occupied
    if occupied:
      assert fields["LF_DETECT_DISTANCE"] == fields["RF_DETECT_DISTANCE"] == (10. if offset_ms < 140 else 14.)


@pytest.mark.parametrize("reverse", [False, True])
def test_display_rear_adrv_hide_does_not_mask_ccnc_white_car(reverse):
  from opendbc.car.hyundai.rear_gap import set_display_rear_slots
  from opendbc.car.hyundai.tests.test_rear_gap import rear_slots

  first = [(4, 7., 1.5), (1, 9., 2.5)]
  second = [(4, 17., 3.5), (5, 19., 4.5)]
  names = ("ADRV_0x1ea", "CCNC_0x162")
  packer = CANPacker("hyundai_canfd_generated")
  parser = CANParser("hyundai_canfd_generated", [(name, 20) for name in names], 2)
  frames = [packer.make_can_msg(name, 2, rear_slots(*(slots[::-1] if reverse else slots)))
            for name, slots in zip(names, (first, second), strict=True)]
  assert parser.update([1_000_000_000, frames]) == {0x1EA, 0x162}
  ret = structs.CarState()
  set_display_rear_slots(ret, fd._fresh_cluster_rx(parser, names[0], 0x1EA), fd._fresh_cluster_rx(parser, names[1], 0x162))
  sides = [(ret.displayRearLeftDistance, ret.displayRearLeftLateral), (ret.displayRearRightDistance, ret.displayRearRightLateral)]
  assert (sides[::-1] if reverse else sides) == [(17., 3.5), (9., 2.5)]

  ret = NS()
  set_display_rear_slots(ret, rear_slots(first[0], first[0]), {})
  assert vars(ret) == {}


def test_icon_codes_replace_only_the_vehicles_beside_us():
  class Code(dict):
    code = 5
  packer = CANPacker("hyundai_canfd_generated")
  for code in (0, 5, 7):
    Code.code = code
    message, = fd._ev6_three_lane_message(packer, 1, None, STAMP, None, scene_slots=Code())
    data = bytes(message[1])
    assert (data[9] & 7, data[12] & 7) == (code, 1)
  plain, = fd._ev6_three_lane_message(packer, 1, None, STAMP, None)
  assert (plain[1][9] & 7, plain[1][12] & 7) == (0, 0)
