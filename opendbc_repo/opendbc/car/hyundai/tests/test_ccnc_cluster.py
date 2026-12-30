import copy
from types import SimpleNamespace

import pytest

from opendbc.can import CANDefine, CANPacker
from opendbc.can.parser import CANParser, get_raw_value
from opendbc.car import structs
from opendbc.car.hyundai import hyundaicanfd
from opendbc.car.hyundai.hyundaicanfd import _select_cluster_background
from opendbc.car.hyundai.values import HyundaiFlags


@pytest.mark.parametrize(
  ("cruise_enabled", "lat_active", "paddle_pressed", "paddle_mode", "expected"),
  (
    (True, True, True, 0, 1),
    (False, True, True, 0, 3),
    (False, False, True, 0, 7),
    (True, True, True, 1, 6),
    (True, True, False, 1, 1),
  ),
)
def test_paddle_background_requires_enabled_paddle_mode(
  cruise_enabled, lat_active, paddle_pressed, paddle_mode, expected,
):
  assert _select_cluster_background(cruise_enabled, lat_active, paddle_pressed, paddle_mode) == expected


@pytest.mark.parametrize('cruise_enabled', (False, True))
@pytest.mark.parametrize('lat_active', (False, True))
def test_model_turn_background_requires_active_steering(cruise_enabled, lat_active):
  normal = 1 if cruise_enabled else 7
  assert _select_cluster_background(cruise_enabled, lat_active, False, 0, turning=True) == (6 if lat_active else normal)


@pytest.mark.parametrize('desire', range(5))
@pytest.mark.parametrize('lat_active', (False, True))
def test_turn_changes_only_background_in_existing_cluster_frame(monkeypatch, desire, lat_active):
  from openpilot.cereal import log
  monkeypatch.setattr(hyundaicanfd, 'Params', lambda: SimpleNamespace(get_int=lambda key: 0, get=lambda key: '0'))
  packer = CANPacker('hyundai_canfd_generated')
  definition = packer.dbc.name_to_msg['ADRV_0x161']
  stock = {key: 0 for key in definition.sigs}
  stock['COUNTER'] = 17
  original = stock.copy()
  model = log.ModelDataV2.new_message()
  model.meta.desire = desire
  state = SimpleNamespace(
    adrv_0x161=stock, out=structs.CarState(), modelV2=model, lfahda_cluster=None,
    cruise_buttons_msg=None, adrv_0x200=None, adrv_0x1ea=None, ccnc_0x162=None,
    is_metric=True, paddle_button_prev=0, softHoldActive=0, trailer_connected=False,
  )
  control = structs.CarControl(latActive=lat_active, enabled=True)

  def messages():
    return hyundaicanfd.create_ccnc_messages(
      SimpleNamespace(flags=HyundaiFlags.CAMERA_SCC), CANPacker('hyundai_canfd_generated'),
      SimpleNamespace(ECAN=0, CAM=2), 5, control, state, control.hudControl, 0, False, False, 0, False, 0, 0)
  actual = messages()
  monkeypatch.setattr(hyundaicanfd, '_select_cluster_background',
                      lambda enabled, lat, paddle, mode, **kwargs: 6 if mode > 0 and paddle else 1 if enabled else 3 if lat else 7)
  baseline = messages()
  assert len(actual) == len(baseline) == 1
  assert (actual[0][0], actual[0][2]) == (baseline[0][0], baseline[0][2]) == (0x161, 0)

  def decode(message):
    return {key: get_raw_value(message[1], sig) for key, sig in definition.sigs.items()}
  values, old = decode(actual[0]), decode(baseline[0])
  assert values['BACKGROUND'] == (6 if lat_active and desire in (1, 2) else 1)
  assert {k: v for k, v in values.items() if k not in ('BACKGROUND', 'CHECKSUM')} == {
    k: v for k, v in old.items() if k not in ('BACKGROUND', 'CHECKSUM')}
  assert values['CHECKSUM'] == hyundaicanfd.hkg_can_fd_checksum(0x161, None, bytearray(actual[0][1]))
  assert stock == original


@pytest.mark.parametrize("distance", (0.0, 1.6, 14.0, 14.1, 20.0, 25.5))
@pytest.mark.parametrize(("message", "detect", "expected_corner", "expected_front"), [
  *(('ADRV_0x1ea', detect, expected, None) for detect, expected in (
    (0, 0), (1, 1), (2, 2), (3, 3), (4, 1), (5, 1), (6, 1), (7, 1),
  )),
  *(('CCNC_0x162', detect, 3, expected) for detect, expected in (
    (1, 3), (2, 4), (3, 3), (4, 4), (5, 5), (6, 6), (7, 7),
    (8, 8), (9, 9), (10, 10), (11, 11), (12, 12), (13, 13), (14, 14),
  )),
  # EV5 supplies nonzero corner geometry while 0x162 DETECT stays hidden.
  ('CCNC_0x162', 0, 3, 0),
])
def test_cluster_objects_restore_corner_state_without_blinking_or_distance_clamp(monkeypatch, message, distance, detect,
                                                                               expected_corner, expected_front):
  monkeypatch.setattr(hyundaicanfd, "Params", lambda: SimpleNamespace(get_int=lambda key: 0))
  packer = CANPacker("hyundai_canfd_generated")
  display_types = CANDefine("hyundai_canfd_generated").dv[message]
  definition = packer.dbc.name_to_msg[message]
  source = {key: 0 for key in definition.sigs}
  for side in ("LF", "RF", "LR", "RR"):
    source[f"{side}_DETECT"] = detect
    source[f"{side}_DETECT_DISTANCE"] = distance
    source[f"{side}_DETECT_LATERAL"] = 2.9
  if message == "CCNC_0x162":
    source.update(FF_DETECT=detect, FF_DISTANCE=81.2, FF_LATERAL=1.3,
                  FF_DETECT_ALT=2, FF_DISTANCE_ALT=42.1, FF_LATERAL_ALT=0.7)
  original = copy.deepcopy(source)
  state = SimpleNamespace(
    out=SimpleNamespace(brakeHoldActive=False, parkingBrake=False, steeringAngleDeg=6.0,
                        leftBlinker=False, rightBlinker=False),
    modelV2=None, lfahda_cluster=None, cruise_buttons_msg=None, adrv_0x161=None, adrv_0x200=None,
    adrv_0x1ea=source if message == "ADRV_0x1ea" else None,
    ccnc_0x162=source if message == "CCNC_0x162" else None,
    radarState=SimpleNamespace(leadOne=SimpleNamespace(status=True, dRel=81.2, yRel=-1.3, vRel=-5.0)),
  )
  cp = SimpleNamespace(flags=HyundaiFlags.CAMERA_SCC.value)
  can = SimpleNamespace(ECAN=0, CAM=2)
  control = SimpleNamespace(latActive=True, enabled=True)
  # FF uses radarState directly, independently of the older HUD distance.
  hud = SimpleNamespace(leadDistance=123.4, leadRadar=1, leadRelSpeed=-5.0)

  for frame in (0, 5, 65, 70, 100, 135, 200):
    messages = hyundaicanfd.create_ccnc_messages(cp, packer, can, frame, control, state, hud,
                                                0, False, False, 0, False, 0, 0)
    assert len(messages) == 1
    address, data, bus = messages[0]
    assert (address, bus) == (definition.address, 0)
    decoded = {key: get_raw_value(data, sig) * sig.factor + sig.offset for key, sig in definition.sigs.items()}
    assert decoded["CHECKSUM"] == hyundaicanfd.hkg_can_fd_checksum(address, None, bytearray(data))
    for side in ("LF", "RF", "LR", "RR"):
      assert decoded[f"{side}_DETECT_DISTANCE"] == pytest.approx(distance)
      assert decoded[f"{side}_DETECT_LATERAL"] == pytest.approx(2.9)
      assert decoded[f"{side}_DETECT"] == (expected_corner if distance != 0 else detect)
      if message == "CCNC_0x162" and distance != 0:
        assert display_types[f"{side}_DETECT"][decoded[f"{side}_DETECT"]] == "GRAY_CAR"
    if message == "CCNC_0x162":
      assert decoded["FF_DETECT"] == (expected_front or 4)
      for key in ("FF_DISTANCE", "FF_LATERAL", "FF_DETECT_ALT", "FF_DISTANCE_ALT", "FF_LATERAL_ALT"):
        assert decoded[key] == pytest.approx(original[key])
    else:
      assert decoded["LANELINE_CURVATURE"] == 2
    assert source == original


@pytest.mark.parametrize("age", [0, 150_000_000, 150_000_001, -1])
@pytest.mark.parametrize("kind", [0, 1, 2, 3, 4])
@pytest.mark.parametrize("candidate", [hyundaicanfd.CAR.KIA_EV6, hyundaicanfd.CAR.HYUNDAI_IONIQ_5, hyundaicanfd.CAR.HYUNDAI_IONIQ_5_N,
                                       hyundaicanfd.CAR.HYUNDAI_IONIQ_6, hyundaicanfd.CAR.KIA_EV9])
def test_hda2_adas_preserves_raw_corner_and_warning(age, kind, candidate):
  name = "ADRV_0x1ea"
  stamp = 1_000_000_000
  packer = CANPacker("hyundai_canfd_generated")
  parser = CANParser("hyundai_canfd_generated", [(name, 20)], 1)
  fields = {"HDA_MODE2": 5, "AUTOLANECHANGE_MSG": 8, "LANE_CHANGING": 2, "LANELINE_LEFT_POSITION": 19,
            "LF_DETECT": kind, "LF_DETECT_DISTANCE": 12.3, "LF_DETECT_LATERAL": 1.2}
  addr, raw, bus = packer.make_can_msg(name, 1, fields)
  data = bytearray(raw)
  data[16] = 0xa6  # Unnamed bits in this DBC.
  data[:2] = hyundaicanfd.hkg_can_fd_checksum(addr, None, data).to_bytes(2, "little")
  assert parser.update([stamp, [(addr, bytes(data), bus)]]) == {addr}
  cp = SimpleNamespace(flags=HyundaiFlags.CANFD_HDA2, carFingerprint=candidate, openpilotLongitudinalControl=True)
  out = hyundaicanfd.create_adrv_messages(cp, packer, SimpleNamespace(ECAN=1), 5, parser, now_nanos=stamp+age)
  assert len(out) == 2
  address, payload, dest = out[0]
  assert (address, dest) == (addr, 1)
  if 0 <= age <= 150_000_000:
    assert payload[3:] == data[3:]
  else:
    sigs = packer.dbc.addr_to_msg[addr].sigs
    assert get_raw_value(payload, sigs["HDA_MODE2"]) == int(candidate != hyundaicanfd.CAR.KIA_EV6)
    assert all(get_raw_value(payload, sigs[field]) == 0 for field in ("LANE_CHANGING", "LF_DETECT"))
  assert int.from_bytes(payload[:2], "little") == hyundaicanfd.hkg_can_fd_checksum(addr, None, payload)


def test_ev6_adas_display_uses_physical_ecan_rx():
  name = "ADRV_0x1ea"
  dbc = "hyundai_canfd_generated"
  parser = CANParser(dbc, [], 1)
  parser._add_message(name, float("nan"), ignore_counter=True)
  packer = CANPacker(dbc)
  addr, data, _ = packer.make_can_msg(name, 1, {"RF_DETECT": 1, "RF_DETECT_DISTANCE": 9.5, "RF_DETECT_LATERAL": 1.2})
  for bus in (129, 193, 2):
    parser.update([100, [(addr, data, bus)]])
    assert not hyundaicanfd.ev6_cluster_corners(parser)
  parser.update([101, [(addr, data, 1)]])
  assert hyundaicanfd.ev6_cluster_corners(parser) == pytest.approx({
    "RF_DETECT": 1, "RF_DETECT_DISTANCE": 9.5, "RF_DETECT_LATERAL": 1.2})
  parser.update([150_000_102, [(addr, data, 129)]])
  assert not hyundaicanfd.ev6_cluster_corners(parser)

  hidden = packer.make_can_msg(name, 1, {"RF_DETECT": 4, "RF_DETECT_DISTANCE": 9.5, "RF_DETECT_LATERAL": 1.2,
                                         "LR_DETECT": 1, "LR_DETECT_DISTANCE": 24.9, "LR_DETECT_LATERAL": 2.4})
  parser.update([200_000_000, [hidden]])
  assert not hyundaicanfd.ev6_cluster_corners(parser)

@pytest.mark.parametrize("target, offset, age, occupied, expected", [
  (-3.5, 0, 100, False, "LF"), (3.5, 0, 100, False, "RF"),
  (-3.5, -3.5, 100, False, None), (-3.5, 0, 250_000_001, False, None),
  (-3.5, 0, 100, True, None), (-1.8, 0, 100, False, None),
])
def test_ev6_vision_only_neighbor(target, offset, age, occupied, expected):
  stamp = 1_000_000_000
  model = SimpleNamespace(timestampEof=stamp, leadsV3=[SimpleNamespace(prob=.9, x=[20], y=[target], yStd=[.25])],
                          laneLineProbs=[.9]*4, laneLines=[SimpleNamespace(x=[0, 20], y=[y, y+offset]) for y in (-5.25, -1.75, 1.75, 5.25)])
  values = {"LF_DETECT": 2} if occupied else {}
  previous = values.copy()
  hyundaicanfd._add_ev6_vision_neighbor(values, model, stamp+age)
  if expected:
    assert values == pytest.approx({f"{expected}_DETECT": 1, f"{expected}_DETECT_DISTANCE": 18.48,
                                    f"{expected}_DETECT_LATERAL": 3.5})
  else:
    assert values == previous


@pytest.mark.parametrize("age,stock_mode", [(0, 0), (250_000_000, 1), (250_000_001, 1), (0, 3), (0, 5)])
def test_ev6_camera_scc_oem_icons(monkeypatch, age, stock_mode):
  from openpilot.cereal import log
  monkeypatch.setattr(hyundaicanfd, "Params", lambda: SimpleNamespace(get_int=lambda key: 0, get=lambda key: "2"))
  packer = CANPacker("hyundai_canfd_generated")
  def blank(name):
    return dict.fromkeys(packer.dbc.name_to_msg[name].sigs, 0)
  stamp = 1_000_000_000
  model = log.ModelDataV2.new_message(timestampEof=stamp)
  stock, corner = blank("ADRV_0x161"), blank("ADRV_0x1ea")
  stock.update(NAV_ICON=4, LCA_RIGHT_ICON=1, LCA_LEFT_ARROW=1)
  corner["HDA_MODE2"] = stock_mode
  cam = SimpleNamespace(ts_nanos={"ADRV_0x161":{"COUNTER":stamp}}, _last_update_nanos=stamp,
                        dat={0x161: bytes(32)}, vl={"ADRV_0x161":stock})
  state = SimpleNamespace(adrv_0x161=stock, adrv_0x1ea=corner, cp_cam=cam, modelV2=model, out=structs.CarState(leftBlinker=True, canValid=True),
                          lfahda_cluster=None, cruise_buttons_msg=None, adrv_0x200=None, ccnc_0x162=blank("CCNC_0x162"), scc_control=None,
                          is_metric=True, paddle_button_prev=0, softHoldActive=0, trailer_connected=False)
  control = structs.CarControl(latActive=True, enabled=True)
  control.hudControl.leftLaneVisible = control.hudControl.rightLaneVisible = True
  state.out.rightBlindspot = True
  radar = log.RadarState.new_message(mdMonoTime=stamp)
  radar.init("leadsRight", 1)
  lead = radar.leadsRight[0]
  lead.status, lead.radar, lead.dRel, lead.yRel = True, True, 12.0, -3.5
  corner.update(LR_DETECT=2, LR_DETECT_DISTANCE=8, LR_DETECT_LATERAL=3)
  cam.ts_nanos["ADRV_0x1ea"] = {"COUNTER": stamp}
  cam.dat[0x1ea] = packer.make_can_msg("ADRV_0x1ea", 2, corner)[1]
  cam.vl["ADRV_0x1ea"] = corner
  model.init("leadsV3", 1)
  target = model.leadsV3[0]
  target.prob, target.x, target.y, target.yStd = .95, [20], [0], [.2]
  model.laneLineProbs = [.9] * 4
  for line, offset in zip(model.init("laneLines", 4), (-5.25, -1.75, 1.75, 5.25)):
    line.x, line.y = [0, 30], [offset, offset]
  state.radarState = radar
  cp = SimpleNamespace(flags=HyundaiFlags.CAMERA_SCC | HyundaiFlags.CANFD_HDA2, carFingerprint=hyundaicanfd.CAR.KIA_EV6, openpilotLongitudinalControl=True)
  msgs = hyundaicanfd.create_ccnc_messages(cp, packer, SimpleNamespace(ECAN=0, CAM=2), 5, control, state, control.hudControl,
                                          0, False, False, 2, False, 0, 0, now_nanos=stamp+age)
  frames = {addr:data for addr,data,_ in msgs}
  def raw(addr,key):
    return get_raw_value(frames[addr], packer.dbc.addr_to_msg[addr].sigs[key])
  assert raw(0x161, "NAV_ICON") == (4 if age <= 150_000_000 else 0)
  assert [raw(0x161,k) for k in ("LCA_RIGHT_ICON","LCA_LEFT_ARROW")] == [1,1]
  assert (raw(0x161, "LANELINE_LEFT"), raw(0x161, "LANELINE_RIGHT")) == (6, 4)
  assert (0x1ea in frames) == (age <= 150_000_000)
  if 0x1ea in frames:
    assert raw(0x1ea, "HDA_MODE2") == stock_mode
    assert raw(0x1ea, "RF_DETECT") == 0  # A fused lead supplies no measured corner position.
  assert raw(0x162, "LR_DETECT") == (1 if age <= 150_000_000 else 0)
  assert raw(0x162, "RR_DETECT") == 0
  assert raw(0x162, "RF_DETECT") == (1 if age <= 250_000_000 else 0)
  assert raw(0x162, "FF_DETECT") == (1 if age <= 250_000_000 else 0)

  # Check a factory notification, then its cancellation on the following frame.
  scene = state.ccnc_0x162
  cam.dat[0x162] = bytes(32)
  cam.vl["CCNC_0x162"] = scene
  for active in (1, 0):
    stamp += 50_000_000
    cam._last_update_nanos = stamp
    for name in ("CCNC_0x162", "ADRV_0x161"):
      cam.ts_nanos[name] = {"COUNTER": stamp}
    stock.update(ALERTS_3=21*active, ALERTS_5=11*active, SOUNDS_3=3*active, LANE_HIGHLIGHT=active)
    scene.update(FF_DETECT=7*active, FF_DISTANCE=20*active, FF_DETECT_ALT=3*active, FF_DISTANCE_ALT=35*active,
                 SIGNS=8*active, FAULT_HDA=active)
    msgs = hyundaicanfd.create_ccnc_messages(cp, packer, SimpleNamespace(ECAN=0, CAM=2), 10, control, state,
                                             control.hudControl, 0, False, False, 2, False, 0, 0, now_nanos=stamp)
    frames = {addr: data for addr, data, _ in msgs}
    for key in ("ALERTS_3", "ALERTS_5", "SOUNDS_3", "LANE_HIGHLIGHT"):
      assert raw(0x161, key) == stock[key]
    for key in ("SIGNS", "FF_DETECT_ALT", "FAULT_HDA"):
      assert raw(0x162, key) == scene[key]
    assert raw(0x162, "FF_DETECT") == (7 if active else 1)
    for enabled, elapsed, visible in ((True, 0, True), (False, 0, False), (True, 150_000_001, False)):
      scene.update(SIGNS=9, SPEEDLIMIT=60, SPEEDLIMIT_FLASH=2, SPEEDLIMIT_WEATHER=1)
      msgs = hyundaicanfd.create_ccnc_messages(cp, packer, SimpleNamespace(ECAN=0, CAM=2), 10, control, state,
        control.hudControl, 0, False, False, 2, False, 0, 0, now_nanos=stamp+elapsed, show_stock_signs=enabled)
      frames = {addr: data for addr, data, _ in msgs}
      for key in ("SIGNS", "SPEEDLIMIT", "SPEEDLIMIT_FLASH", "SPEEDLIMIT_WEATHER"):
        assert raw(0x162, key) == (scene[key] if visible else 0)


@pytest.fixture
def sorento_cluster(monkeypatch):
  from openpilot.cereal import log
  db = "hyundai_canfd_generated"
  now = 3_000_000_000
  names = {0x161: "ADRV_0x161", 0x162: "CCNC_0x162", 0x1ea: "ADRV_0x1ea", 0x1b5: "CCNC_0x1B5"}
  packer, source = CANPacker(db), CANPacker(db)
  cam = CANParser(db, [(name, 20) for name in names.values()], 2)
  cp = SimpleNamespace(flags=HyundaiFlags.CAMERA_SCC, carFingerprint=hyundaicanfd.CAR.KIA_SORENTO_2024,
                       openpilotLongitudinalControl=True, wheelbase=2.81, steerRatio=13.5)
  control = structs.CarControl(enabled=True, latActive=True)
  model = log.ModelDataV2.new_message(timestampEof=now)
  state = SimpleNamespace(out=structs.CarState(canValid=True, gearShifter="drive", vEgo=15.), modelV2=model,
                          radarState=None, lfahda_cluster=None, scc_control=None, cruise_buttons_msg=None, cp_cam=cam,
                          adrv_0x161=None, adrv_0x1ea=None, adrv_0x200=None, ccnc_0x162=None, is_metric=True,
                          paddle_button_prev=1, softHoldActive=0, trailer_connected=False, cluster_road_limit_kph=0)
  state.out.cruiseState.available = True
  config = {"HDPuse": 0}
  monkeypatch.setattr(hyundaicanfd, "Params", lambda: SimpleNamespace(get_int=lambda key: 0, get=config.get))

  def send(hud=None, scene=None, animation=None, *, lanes=None, lane_age=0, age=0, signs=True, corners=0, standby=False):
    for address, fields in ((0x1b5, lanes), (0x161, hud), (0x162, scene), (0x1ea, animation)):
      if fields is None:
        continue
      name = names[address]
      _, data, _ = source.make_can_msg(name, 2, fields)
      data = bytearray(data)
      if address == 0x161:
        data[4] |= 0x80  # unnamed bit
      data[:2] = hyundaicanfd.hkg_can_fd_checksum(address, None, data).to_bytes(2, "little")
      stamp = now - lane_age if address == 0x1b5 else now
      assert address in cam.update([stamp, [(address, bytes(data), 2)]])
      setattr(state, name.lower(), cam.vl[name])
    frames = {}
    for a, data, bus in hyundaicanfd.create_ccnc_messages(
        cp, packer, SimpleNamespace(ECAN=0, CAM=2), 5, control, state, control.hudControl, 0, False, False, corners, False, 0, 1,
        now_nanos=now + age, show_stock_signs=signs, sorento_hud_three_lane=standby):
      assert bus == 0
      assert int.from_bytes(data[:2], "little") == hyundaicanfd.hkg_can_fd_checksum(a, None, data)
      if a == 0x161 and cp.carFingerprint != hyundaicanfd.CAR.KIA_EV6:
        assert data[4] & 0x80
      frames[a] = {k: get_raw_value(data, sig) for k, sig in packer.dbc.addr_to_msg[a].sigs.items()}
    return frames
  return SimpleNamespace(cp=cp, send=send, control=control, state=state, model=model, config=config, now=now)


def test_kia_positioned_objects_wire(sorento_cluster):
  f = sorento_cluster
  f.state.cluster_scene_slots = {"FF": (4., -.4, "person"), "LF": (5., 3., "motorcycle"), "RF": (5.2, 4., "car"),
                                "LR": (2., 2.4, "box"), "RR": (3., 2.8, "box")}
  # Stock's hidden left-rear ADRV slot and occupied right-rear ccNC slot win on both packets.
  frames = f.send(scene={"RR_DETECT": 2, "RR_DETECT_DISTANCE": 9.}, animation={"LR_DETECT": 4, "LR_DETECT_DISTANCE": 12.})
  ccnc, adrv = frames[0x162], frames[0x1ea]
  assert (ccnc["FF_DETECT"], ccnc["FF_DISTANCE"], ccnc["FF_LATERAL"]) == (7, 40, 124)
  assert (ccnc["LF_DETECT"], ccnc["RF_DETECT"], ccnc["LR_DETECT"], ccnc["RR_DETECT_DISTANCE"]) == (11, 3, 0, 90)
  assert (adrv["LF_DETECT"], adrv["RF_DETECT"], adrv["RF_DETECT_DISTANCE"], adrv["RF_DETECT_LATERAL"]) == (0, 1, 52, 40)
  assert (adrv["LR_DETECT"], adrv["LR_DETECT_DISTANCE"], adrv["RR_DETECT"]) == (4, 120, 0)
  assert 0x162 not in f.send(age=150_000_001)
  assert 0x1ea not in f.send(age=150_000_001)
  f.state.cluster_scene_slots = {}
  assert f.send(scene={}, animation={})[0x162]["LF_DETECT"] == 0


def test_the_vehicle_ahead_of_our_lead_gets_the_second_slot(sorento_cluster):
  from openpilot.cereal import log
  f = sorento_cluster
  radar = f.state.radarState = log.RadarState.new_message(mdMonoTime=f.now)
  one, two = radar.leadOne, radar.leadTwo
  one.status = one.radar = two.status = two.radar = True
  one.dRel, one.vLead, two.dRel, two.vLead = 20., 15., 45., 15.
  f.state.cluster_scene_slots = {}
  own = f.send(scene={}, animation={})[0x162]
  assert own["FF_DETECT"] and own["FF_DISTANCE"] == 200 and own["FF_DETECT_ALT"] == 1 and own["FF_DISTANCE_ALT"] == 450
  stock = f.send(scene={"FF_DETECT_ALT": 3, "FF_DISTANCE_ALT": 60.}, animation={})[0x162]
  assert stock["FF_DETECT_ALT"] == 3 and stock["FF_DISTANCE_ALT"] == 600
  for key, value in (("dRel", 25.), ("yRel", 3.2), ("vLead", 0.), ("radar", False), ("dRel", 130.)):
    before = getattr(two, key)
    setattr(two, key, value)
    assert f.send(scene={}, animation={})[0x162]["FF_DETECT_ALT"] == 0, key
    setattr(two, key, before)
  radar.mdMonoTime = f.now - 300_000_000
  assert f.send(scene={}, animation={})[0x162]["FF_DETECT_ALT"] == 0
  radar.mdMonoTime = f.now
  f.state.cluster_scene_slots = None  # not chosen, or not a Kia
  assert f.send(scene={}, animation={})[0x162]["FF_DETECT_ALT"] == 0


@pytest.mark.parametrize("engaged", [True, False])
def test_ev6_rear_neighbors_both_display_frames(sorento_cluster, engaged):
  f = sorento_cluster
  f.cp.carFingerprint = hyundaicanfd.CAR.KIA_EV6
  f.cp.flags |= HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2
  f.control.enabled = f.control.latActive = engaged
  f.state.cluster_scene_slots = {"LR": (3.6, 3., "scan"), "RR": (6., 3.2, "scan"), "RF": (9., 3., "car")}
  frames = f.send(scene={}, animation={}, corners=1)
  for addr in (0x1ea, 0x162):
    assert [frames[addr][side+"_DETECT_DISTANCE"] for side in ("LR", "RR", "RF")] == [36, 60, 90]
    assert frames[addr]["LR_DETECT"] == frames[addr]["RR_DETECT"] == 1
    assert frames[addr]["RF_DETECT"] == (3 if addr == 0x162 else 1)
  del f.state.cluster_scene_slots["RR"]
  frames = f.send(scene={}, animation={}, corners=1)
  for addr in (0x1ea, 0x162):
    assert frames[addr]["LR_DETECT"] == 1 and frames[addr]["RR_DETECT"] == 0


def test_sorento_sector_track_fills_only_free_slots(sorento_cluster):
  f = sorento_cluster
  f.cp.flags |= HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2
  f.state.cluster_scene_slots = {"LR": (4.2, 2.9, "scan"), "RR": (6., 3., "scan"), "LF": (8., 3., "truck"), "RF": (7., 3., "car")}
  frames = f.send(scene={"RR_DETECT": 2, "RR_DETECT_DISTANCE": 9.}, animation={}, corners=1)
  for addr in (0x162, 0x1ea):
    assert frames[addr]["LR_DETECT"] == 1
    assert frames[addr]["LR_DETECT_DISTANCE"] == 42
    assert frames[addr]["LR_DETECT_LATERAL"] == 29
    assert frames[addr]["LF_DETECT"] == (5 if addr == 0x162 else 1)
    assert frames[addr]["RF_DETECT"] == (3 if addr == 0x162 else 1)
  assert frames[0x162]["RR_DETECT_DISTANCE"] == 90
  assert frames[0x1ea]["RR_DETECT"] == 0
  f.state.cluster_scene_slots = {"LF": (2.1, 3., "scan")}
  frames = f.send(scene={}, animation={}, corners=1)
  for addr in (0x162, 0x1ea):
    assert frames[addr]["LR_DETECT"] == 0 and frames[addr]["LF_DETECT"] == 1


@pytest.mark.parametrize('ccnc', [False, True])
def test_kia_cluster_crossing_does_not_duplicate_an_existing_neighbor(ccnc):
  slots = {"LR": (.5, 3., "scan"), "RR": (5., 3., "scan")}
  stock = {side+"_DETECT"+field: value for side in ("LF", "RF")
           for field, value in (("", 1), ("_DISTANCE", 1.), ("_LATERAL", 3.2))}
  values = {}
  hyundaicanfd._fill_cluster_scene(values, {"LR_DETECT": 0}, slots, ccnc=ccnc, other_stock=stock)
  assert "LR_DETECT" not in values and values["RR_DETECT"] == 1


def test_kia_nearer_object_replaces_only_a_host_side_box():
  values = {"RF_DETECT": 1, "RF_DETECT_DISTANCE": 24., "RF_DETECT_LATERAL": 3.}
  slots = {"RF": (6., 2.5, "motorcycle")}
  original = values.copy()
  hyundaicanfd._fill_cluster_scene(values, original, slots, ccnc=True)
  assert values == original
  hyundaicanfd._fill_cluster_scene(values, {"RF_DETECT": 0}, slots, ccnc=True)
  assert values == {"RF_DETECT": 11, "RF_DETECT_DISTANCE": 6., "RF_DETECT_LATERAL": 2.5}


@pytest.mark.parametrize("candidate", [hyundaicanfd.CAR.HYUNDAI_IONIQ_5, hyundaicanfd.CAR.HYUNDAI_IONIQ_5_PE,
                                       hyundaicanfd.CAR.HYUNDAI_IONIQ_5_N, hyundaicanfd.CAR.HYUNDAI_IONIQ_6])
def test_ioniq_cluster_uses_present_hda2_messages(sorento_cluster, candidate):
  f = sorento_cluster
  f.cp.carFingerprint = candidate
  assert not hyundaicanfd.has_hda2_cluster(f.cp)
  f.cp.flags |= HyundaiFlags.CANFD_HDA2
  assert hyundaicanfd.has_hda2_cluster(f.cp)
  assert f.send() == {}
  frames = f.send(hud={"NAV_ICON": 4}, scene={"SPEEDLIMIT": 80}, animation={"LR_DETECT": 2, "LR_DETECT_DISTANCE": 9})
  assert frames[0x161]["NAV_ICON"] == 4
  assert frames[0x162]["SPEEDLIMIT"] == 80
  assert frames[0x1ea]["LR_DETECT"] == 2
  assert f.send(age=150_000_001) == {}
  f.state.out.canTimeout = True
  assert f.send() == {}


@pytest.mark.parametrize("candidate", [hyundaicanfd.CAR.KIA_SORENTO_2024, hyundaicanfd.CAR.KIA_EV6])
def test_kia_nav_icon_follows_the_current_oem_indication(sorento_cluster, candidate):
  f = sorento_cluster
  f.cp.carFingerprint = candidate
  if candidate == hyundaicanfd.CAR.KIA_EV6:
    f.cp.flags |= HyundaiFlags.CANFD_HDA2
  f.state.out.vehicleNaviAvailable = True
  f.state.hda_info_4a3 = {"LinkClass": 1}
  f.state.vehicleNaviRoadClass = 2
  f.control.hudControl.activeCarrot = 2
  for icon in (0, 1, 2, 4, 0):
    frame = f.send(hud={"NAV_ICON": icon, "ALERTS_2": 7})[0x161]
    assert (frame["NAV_ICON"], frame["ALERTS_2"]) == (icon, 7)
  f.send(hud={"NAV_ICON": 2})
  # An idle parser clock cannot extend the lifetime of a lit NAV icon.
  stale = f.send(age=150_000_001)
  assert 0x161 not in stale or stale[0x161]["NAV_ICON"] == 0


def test_ev6_white_lane_requires_recent_observation_per_side(sorento_cluster):
  f = sorento_cluster
  f.cp.carFingerprint = hyundaicanfd.CAR.KIA_EV6
  f.cp.flags |= HyundaiFlags.CANFD_HDA2
  f.control.latActive = False
  f.control.hudControl.leftLaneVisible = f.control.hudControl.rightLaneVisible = True
  f.model.laneLineProbs = [0, .85, .2, 0]
  def colors(**stock):
    hud = f.send(hud=stock)[0x161]
    return hud["LANELINE_LEFT"], hud["LANELINE_RIGHT"]
  assert colors() == (2, 0)
  f.model.timestampEof = f.now - 250_000_001
  assert colors() == (0, 0)
  f.model.timestampEof = f.now
  assert colors(LANELINE_LEFT=1, LANELINE_RIGHT=4) == (1, 4)
  assert colors(LANELINE_LEFT=6) == (6, 0)
  f.state.out.leftBlindspot = True
  assert colors() == (4, 0)


@pytest.mark.parametrize("kind", range(15))
def test_sorento_passes_oem_objects_and_signs_at_wire(sorento_cluster, kind):
  f = sorento_cluster
  side = kind % 4
  fields = dict(FF_DETECT=kind, FF_DISTANCE=22., FF_LATERAL=1.2, FF_DETECT_ALT=side,
                SIGNS=(8, 9, 24, 0)[side], SPEEDLIMIT=50, SPEEDLIMIT_FLASH=2, SPEEDLIMIT_WEATHER=side,
                FAULT_HDA=1, LF_DETECT=3, LF_DETECT_DISTANCE=9.)
  frame = f.send(scene=fields)[0x162]
  assert {k: frame[k] for k in fields} == {**fields, "FF_DISTANCE": 220, "FF_LATERAL": 12, "LF_DETECT_DISTANCE": 90}
  cleared = f.send(scene={})[0x162]
  assert all(cleared[k] == 0 for k in fields)


@pytest.mark.parametrize("mode,nav,enabled,cyan", [(0, 2, True, False), (1, 1, True, False), (1, 2, True, True),
                                                   (2, 0, True, True), (2, 2, False, False)])
def test_sorento_lanes_target_hdp_and_background(sorento_cluster, mode, nav, enabled, cyan):
  f = sorento_cluster
  f.config["HDPuse"] = mode
  f.control.enabled = enabled
  f.control.hudControl.activeCarrot = nav
  f.model.meta.desire = "turnRight"
  stock = dict(CENTERLINE=1, LANELINE_LEFT=2, LANELINE_RIGHT=6, LANE_HIGHLIGHT=3,
               TARGET=3, TARGET_DISTANCE=38, LANELINE_LEFT_POSITION=15, ALERTS_3=19, SOUNDS_3=2)
  frame = f.send(hud=stock)[0x161]
  assert all(frame[k] == v for k, v in stock.items() if k != "TARGET_DISTANCE")
  assert frame["TARGET_DISTANCE"] == get_raw_value(f.state.cp_cam.dat[0x161], f.state.cp_cam.dbc.addr_to_msg[0x161].sigs["TARGET_DISTANCE"])
  assert frame["BACKGROUND"] == (1 if enabled else 3)
  assert frame["LANE_RIGHT"] == 1
  assert (frame["CAR_CIRCLE"] == 2) == cyan
  assert (frame["HDA_ICON"] == 5) == cyan
  assert f.send(hud={"CAR_CIRCLE": 2, "HDA_ICON": 5})[0x161]["CAR_CIRCLE"] == 2


@pytest.mark.parametrize("warning", ["stockFcw", "stockAeb", "fcw", "oem_red", "collision_popup"])
def test_sorento_real_warning_then_release(sorento_cluster, warning):
  f = sorento_cluster
  f.config["HDPuse"] = 2
  f.model.meta.desire = "turnLeft"
  source = {}
  if warning in ("stockFcw", "stockAeb"):
    setattr(f.state.out, warning, True)
  elif warning == "fcw":
    f.control.hudControl.visualAlert = "fcw"
  elif warning == "oem_red":
    source["BACKGROUND"] = 6
  else:
    source["ALERTS_2"] = 7
    source["SOUNDS_2"] = 3
  frame = f.send(hud=source)[0x161]
  assert (frame["CAR_CIRCLE"], frame["BACKGROUND"]) == (2, 6)
  assert all(frame[k] == v for k, v in source.items())
  f.state.out.stockAeb = f.state.out.stockFcw = False
  f.control.hudControl.visualAlert = "none"
  for bg in (0, 1, 3, 4, 7):
    assert f.send(hud={"BACKGROUND": bg})[0x161]["BACKGROUND"] == (bg or 1)


@pytest.mark.parametrize("active", [True, False])
def test_sorento_speed_limit_priority_and_health(sorento_cluster, active):
  f = sorento_cluster
  f.state.cluster_road_limit_kph = 70
  frame = f.send(scene={}, signs=active)[0x162]
  assert (frame["SPEEDLIMIT"], frame["SPEEDLIMIT_FLASH"]) == ((70, 2) if active else (0, 0))
  for limit, flash, weather in ((40, 2, 1), (0, 1, 0), (40, 4, 0), (0, 0, 2)):
    frame = f.send(scene=dict(SPEEDLIMIT=limit, SPEEDLIMIT_FLASH=flash, SPEEDLIMIT_WEATHER=weather), signs=active)[0x162]
    assert (frame["SPEEDLIMIT"], frame["SPEEDLIMIT_FLASH"], frame["SPEEDLIMIT_WEATHER"]) == ((limit, flash, weather) if active else (0, 0, 0))
  f.state.is_metric = False
  assert f.send(scene={})[0x162]["SPEEDLIMIT"] == 0
  f.state.is_metric = True
  f.state.cluster_road_limit_kph = 0
  assert f.send(scene={})[0x162]["SPEEDLIMIT_FLASH"] == 0
  assert f.send(hud={}, scene={}, age=150_000_001) == {}
  f.state.out.canValid = False
  assert f.send(hud={}, scene={}) == {}


def test_sorento_lane_change_requires_execution_and_camera_message(sorento_cluster):
  f = sorento_cluster
  f.model.meta.desire = "laneChangeRight"
  f.model.meta.laneChangeState = "preLaneChange"
  f.model.meta.laneChangeDirection = "right"
  assert f.send(hud={})[0x161]["LANE_RIGHT"] == 0
  f.model.meta.laneChangeState = "laneChangeStarting"
  f.state.out.rightBlinker = True
  frames = f.send(hud={})
  assert set(frames) == {0x161}
  assert (frames[0x161]["LANE_RIGHT"], frames[0x161]["LCA_RIGHT_ARROW"]) == (1, 2)
  assert f.send(animation={})[0x1ea]["LANE_CHANGING"] == 4
  f.state.out.rightBlindspot = True
  frames = f.send(hud={}, animation={})
  assert frames[0x161]["LANE_RIGHT"] == frames[0x1ea]["LANE_CHANGING"] == 0
  assert frames[0x161]["LANELINE_RIGHT"] == 4


@pytest.mark.parametrize("left,right,quality_l,quality_r,age,expected", [
  (-.005, -.005, 3, 3, 0, (4, 0)), (.005, .005, 3, 3, 0, (3, 1)),
  (.005, -.005, 0, 3, 0, (4, 0)), (.005, -.005, 3, 3, 0, (0, 0)),
  (.005, .005, 0, 2, 0, (0, 0)), (-.032768, .032767, 3, 3, 0, (0, 0)),
  (0., 0., 3, 3, 0, (0, 0)), (.005, .005, 3, 3, 150_000_001, (0, 0)),
])
def test_sorento_curve_uses_camera_boundaries(sorento_cluster, left, right, quality_l, quality_r, age, expected):
  f = sorento_cluster
  f.state.out.steeringAngleDeg = 0.  # With the wheel centered, the camera supplies the road ahead.
  lanes = dict(LEFT_CURVATURE=left, RIGHT_CURVATURE=right, LEFT_QUAL=quality_l, RIGHT_QUAL=quality_r)
  frames = f.send(hud={}, animation={}, lanes=lanes, lane_age=age)
  for addr in (0x161, 0x1ea):
    assert (frames[addr]["LANELINE_CURVATURE"], frames[addr]["LANELINE_CURVATURE_DIRECTION"]) == expected


@pytest.mark.parametrize("moving", [True, False])
def test_sorento_centering_guides_follow_wheel_and_release(sorento_cluster, moving):
  f = sorento_cluster
  state = f.state.out
  state.vEgo = 15. if moving else 0.
  f.control.hudControl.leftLaneVisible = f.control.hudControl.rightLaneVisible = False
  for angle, curve in ((45., (15, 0)), (-45., (14, 1)), (-3., (0, 1)), (0., (0, 0))):
    state.steeringAngleDeg = angle
    frames = f.send(hud={"LANELINE_RIGHT": 1}, animation={})
    assert (frames[0x161]["LANELINE_LEFT"], frames[0x161]["LANELINE_RIGHT"]) == (2, 2)
    for address in (0x161, 0x1ea):
      assert (frames[address]["LANELINE_CURVATURE"], frames[address]["LANELINE_CURVATURE_DIRECTION"]) == curve
  state.steeringAngleDeg = -45.
  f.control.latActive = False
  assert f.send(hud={})[0x161]["LANELINE_LEFT"] == 0
  f.control.latActive = True
  for field, value in (("steerFaultTemporary", True), ("steerFaultPermanent", True), ("gearShifter", "reverse")):
    old = getattr(state, field)
    setattr(state, field, value)
    frame = f.send(hud={"LANELINE_LEFT": 1}, animation={})[0x161]
    assert (frame["LANELINE_LEFT"], frame["LANELINE_RIGHT"], frame["LANELINE_CURVATURE_DIRECTION"]) == (1, 0, 0)
    setattr(state, field, old)
  state.leftBlindspot = True
  assert f.send(hud={})[0x161]["LANELINE_LEFT"] == 4
  state.leftBlindspot = False
  f.control.hudControl.rightLaneDepart = True
  frame = f.send(hud={"LANELINE_LEFT": 4})[0x161]
  assert (frame["LANELINE_LEFT"], frame["LANELINE_RIGHT"]) == (4, 4)


def test_sorento_curvature_preserves_original_and_releases(sorento_cluster):
  f = sorento_cluster
  lanes = {"LEFT_CURVATURE": -.005, "LEFT_QUAL": 3}
  original = {"LANELINE_CURVATURE": 0, "LANELINE_CURVATURE_DIRECTION": 1}
  frames = f.send(hud=original, animation=original, lanes=lanes)
  for addr in (0x161, 0x1ea):
    assert all(frames[addr][k] == v for k, v in original.items())
  assert f.send(hud={}, animation={})[0x161]["LANELINE_CURVATURE"] == 4
  assert f.send(hud={}, lanes={})[0x161]["LANELINE_CURVATURE"] == 0
  f.control.latActive = False
  assert f.send(hud={}, lanes=lanes)[0x161]["LANELINE_CURVATURE"] == 0
  f.control.latActive = True
  f.state.out.gearShifter = "reverse"
  assert f.send(hud={}, lanes=lanes)[0x161]["LANELINE_CURVATURE"] == 0


@pytest.mark.parametrize("side,checking,changing", [("left", 1, 3), ("right", 2, 4)])
def test_sorento_cluster_distinguishes_checking_from_execution(sorento_cluster, side, checking, changing):
  f = sorento_cluster
  f.model.meta.laneChangeState, f.model.meta.laneChangeDirection = "preLaneChange", side
  setattr(f.state.out, side + "Blinker", True)
  frames = f.send(hud={})
  assert set(frames) == {0x161}
  hud = frames[0x161]
  assert (hud["ALERTS_3"], hud["LANE_" + side.upper()], hud["LCA_" + side.upper() + "_ARROW"]) == (18, 0, 2)
  assert not any(hud[f"SOUNDS_{i}"] for i in range(1, 5))
  for warning in ({"ALERTS_2": 9}, {"ALERTS_3": 21}, {"BCA_LEFT": 2}, {"SOUNDS_1": 3}, {"BACKGROUND": 6}):
    hud = f.send(hud=warning)[0x161]
    assert hud["ALERTS_3"] == warning.get("ALERTS_3", 0)
    assert all(hud[key] == val for key, val in warning.items())
  f.control.hudControl.driverMonitoringAlert = 2
  assert f.send(hud={})[0x161]["ALERTS_3"] == 0
  f.control.hudControl.driverMonitoringAlert = 0
  frames = f.send(hud={}, animation={})
  assert (frames[0x161]["ALERTS_3"], frames[0x1ea]["LANE_CHANGING"]) == (0, checking)
  assert not (frames[0x1ea]["LEFT_BLINK_HOLD"] or frames[0x1ea]["RIGHT_BLINK_HOLD"])
  for stock in ({"LANE_CHANGING": 4}, {"HDA_MODE2": 5}, {"AUTOLANECHANGE_MSG": 2}):
    assert f.send(animation=stock)[0x1ea]["LANE_CHANGING"] == stock.get("LANE_CHANGING", 0)
  for phase in ("laneChangeStarting", "laneChangeFinishing"):
    f.model.meta.laneChangeState = phase
    frames = f.send(hud={}, animation={})
    assert (frames[0x161]["LANE_" + side.upper()], frames[0x1ea]["LANE_CHANGING"]) == (1, changing)
  f.model.meta.laneChangeState = "off"
  frames = f.send(hud={}, animation={})
  assert (frames[0x161]["LANE_" + side.upper()], frames[0x1ea]["LANE_CHANGING"]) == (0, 0)


@pytest.mark.parametrize("side", ["left", "right"])
def test_sorento_ccnc_arrows_and_observed_lines_without_three_lane_frame(sorento_cluster, side):
  f = sorento_cluster
  state, hud = f.state.out, f.control.hudControl
  setattr(state, side + "Blinker", True)
  hud.leftLaneVisible = hud.rightLaneVisible = True
  stock = dict(LANELINE_LEFT_POSITION=15, LANELINE_RIGHT_POSITION=15, LANELINE_LEFT=2, LANELINE_RIGHT=2)
  lanes = dict(LEFT_POSITION=-1.2, RIGHT_POSITION=2.4, LEFT_QUAL=2, RIGHT_QUAL=3)
  def positions(source=stock, **kw):
    frames = f.send(hud=source, lanes=lanes, **kw)
    assert set(frames) == {0x161}
    msg = frames[0x161]
    return msg["LANELINE_LEFT_POSITION"], msg["LANELINE_RIGHT_POSITION"], msg
  left, right, msg = positions()
  assert (left, right, msg["LCA_" + side.upper() + "_ARROW"]) == (10, 20, 2)
  assert (msg["LANELINE_LEFT"], msg["LANELINE_RIGHT"]) == (6, 6)
  lanes.update(LEFT_POSITION=-2.4, RIGHT_POSITION=1.2)
  assert positions()[:2] == (20, 10)
  assert positions(lane_age=150_000_001)[:2] == (15, 15)
  assert positions(dict(stock, LANELINE_LEFT_POSITION=9, LANELINE_RIGHT_POSITION=21))[:2] == (9, 21)
  for warning in (dict(ALERTS_3=21), dict(BCA_LEFT=1), dict(BACKGROUND=6)):
    assert positions(dict(stock, **warning))[:2] == (15, 15)
  for key, value, expected in (("RIGHT_QUAL", 1, (21, 15)), ("RIGHT_POSITION", 2.0248375, (21, 15)),
                               ("LEFT_POSITION", 1.2, (15, 15)), ("RIGHT_POSITION", 6.0, (15, 15))):
    old = lanes[key]
    lanes[key] = value
    assert positions()[:2] == expected
    lanes[key] = old
  state.leftBlinker = state.rightBlinker = True
  assert positions()[:2] == (15, 15)
  state.leftBlinker = state.rightBlinker = False
  left, right, msg = positions()
  assert (left, right, msg["LCA_LEFT_ARROW"], msg["LCA_RIGHT_ARROW"]) == (15, 15, 0, 0)


def test_sorento_radar_only_fills_empty_target_slots(sorento_cluster):
  from openpilot.cereal import log
  f = sorento_cluster
  radar = f.state.radarState = log.RadarState.new_message(mdMonoTime=f.now)
  radar.leadOne.status, radar.leadOne.dRel, radar.leadOne.yRel = True, 25., 1.
  for scene, kind in (({}, 2), ({"FF_DETECT": 9}, 9), ({"FF_DETECT_ALT": 3}, 0)):
    out = f.send(hud={}, scene=scene)
    assert out[0x161]["TARGET"] == 1
    assert out[0x162]["FF_DETECT"] == kind
  for stale, fault in ((True, False), (False, True)):
    radar.mdMonoTime = f.now - (250_000_001 if stale else 0)
    radar.radarErrors.canError = fault
    out = f.send(hud={}, scene={})
    assert out[0x161]["TARGET"] == out[0x162]["FF_DETECT"] == 0


@pytest.mark.parametrize("lat_active", [True, False])
def test_sorento_standby_keeps_neighbors_without_claiming_cruise(sorento_cluster, lat_active):
  f = sorento_cluster
  f.control.enabled, f.control.latActive = False, lat_active
  f.state.cluster_scene_slots = {"LF": (18., 3.4, "car"), "RF": (12., 3.2, "box"), "RR": (5., 3.1, "box")}
  stock = dict(LANELINE_LEFT_POSITION=15, LANELINE_RIGHT_POSITION=15, LANE_ZOOM=1)
  lanes = dict(LEFT_POSITION=-1.2, RIGHT_POSITION=2.4, LEFT_QUAL=2, RIGHT_QUAL=3)
  scene = dict(LR_DETECT=3, LR_DETECT_DISTANCE=4., LR_DETECT_LATERAL=3.)
  before = f.send(hud=stock, scene=scene, lanes=lanes)
  after = f.send(hud=stock, scene=scene, lanes=lanes, standby=True)
  assert set(before) == set(after) == {0x161, 0x162}
  for addr in before:
    changed = {k for k, v in before[addr].items() if after[addr][k] != v} - {"COUNTER", "CHECKSUM"}
    assert changed == ({"CAR_CIRCLE", "LANELINE_LEFT_POSITION", "LANELINE_RIGHT_POSITION"} if addr == 0x161 else set())
  hud = after[0x161]
  assert (hud["CAR_CIRCLE"], hud["LANELINE_LEFT_POSITION"], hud["LANELINE_RIGHT_POSITION"]) == (1, 10, 20)
  assert (hud["HDA_ICON"], hud["SETSPEED_HUD"], hud["DISTANCE_SPACING"], hud["TARGET"]) == (1, 1, 0, 0)
  assert [after[0x162][k + "_DETECT"] for k in ("LF", "RF", "LR", "RR")] == [3, 1, 3, 1]
  f.state.cluster_scene_slots = {}
  cleared = f.send(hud=stock, scene={}, standby=True, lanes=lanes, lane_age=150_000_001)
  assert not any(cleared[0x162][k + "_DETECT"] for k in ("LF", "RF", "LR", "RR"))
  assert cleared[0x161]["LANELINE_LEFT_POSITION"] == cleared[0x161]["LANELINE_RIGHT_POSITION"] == 15
  assert f.send(hud=stock, scene={})[0x161]["CAR_CIRCLE"] == 0


@pytest.mark.parametrize("condition", ["active", "long", "reverse", "park", "fault", "stale", "takeover", "aeb", "fcw",
                                       "departure", "dm", "oem", "camera", "blind", "stock_scc"])
def test_sorento_standby_yields_to_oem(sorento_cluster, condition):
  f = sorento_cluster
  f.control.enabled = condition == "active"
  f.control.longActive = condition == "long"
  f.control.hudControl.leftLaneDepart = condition == "departure"
  f.control.hudControl.driverMonitoringAlert = int(condition == "dm")
  f.state.out.stockAeb = condition == "aeb"
  f.state.out.stockFcw = condition == "fcw"
  if condition in ("reverse", "park"):
    f.state.out.gearShifter = condition
  f.cp.openpilotLongitudinalControl = condition != "stock_scc"
  stock = dict(LANELINE_LEFT_POSITION=15, LANELINE_RIGHT_POSITION=15, ALERTS_2=9 if condition == "takeover" else 0,
               CAR_CIRCLE=2 if condition == "oem" else 0, BCA_LEFT=int(condition == "blind"))
  lanes = dict(LEFT_POSITION=-1.2, RIGHT_POSITION=2.4, LEFT_QUAL=2, RIGHT_QUAL=3)
  scene = None if condition == "camera" else dict(FAULT_SCC=int(condition == "fault"))
  if condition == "stale":
    f.send(scene={})
    f.state.cp_cam.ts_nanos["CCNC_0x162"]["COUNTER"] = f.now - 150_000_001
    scene = None
  hud = f.send(hud=stock, scene=scene, lanes=lanes, standby=True)[0x161]
  assert hud["CAR_CIRCLE"] == (1 if condition == "active" else stock["CAR_CIRCLE"])
  assert (hud["LANELINE_LEFT_POSITION"], hud["LANELINE_RIGHT_POSITION"]) == (15, 15)


def test_sorento_standby_requires_live_display_frames(sorento_cluster):
  f = sorento_cluster
  f.control.enabled = False
  assert f.send(scene={}, standby=True).keys() == {0x162}
  assert f.send(hud={}, scene={}, age=150_000_001, standby=True) == {}
  f.state.out.canValid = False
  assert f.send(hud={}, scene={}, standby=True) == {}
  f.state.out.canValid, f.state.out.canTimeout = True, True
  assert f.send(hud={}, scene={}, standby=True) == {}


def test_sorento_standby_does_not_change_ev6(sorento_cluster):
  f = sorento_cluster
  f.cp.carFingerprint = hyundaicanfd.CAR.KIA_EV6
  f.control.enabled = False
  assert f.send(hud={}, scene={}, standby=True)[0x161]["CAR_CIRCLE"] == 0


def test_sorento_unclassified_neighbors_use_boxes_and_preserve_oem_class(sorento_cluster):
  from openpilot.cereal import log
  f = sorento_cluster
  radar = f.state.radarState = log.RadarState.new_message(mdMonoTime=f.now)
  for side, y in (("leadsLeft", 3.2), ("leadsRight", -2.8)):
    lead = radar.init(side, 1)[0]
    lead.status, lead.radar, lead.dRel, lead.yRel = True, True, 18., y
  fields = dict(RF_DETECT=7, RF_DETECT_DISTANCE=13., RF_DETECT_LATERAL=3.)
  scene = f.send(scene=fields)[0x162]
  assert (scene["LF_DETECT"], scene["LF_DETECT_DISTANCE"], scene["LF_DETECT_LATERAL"]) == (1, 180, 32)
  assert (scene["RF_DETECT"], scene["RF_DETECT_DISTANCE"], scene["RF_DETECT_LATERAL"]) == (7, 130, 30)
  radar.leadsLeft[0].status = False
  scene = f.send(scene={})[0x162]
  assert scene["LF_DETECT"] == 0 and scene["RF_DETECT"] == 1
  radar.mdMonoTime -= 250_000_001
  assert f.send(scene={})[0x162]["RF_DETECT"] == 0


def test_sorento_displays_four_located_neighbors_without_reusing_hidden_or_old_slots(sorento_cluster):
  f = sorento_cluster
  sides = ("LF", "RF", "LR", "RR")
  targets = {}
  for side, distance in zip(sides, (17., 26., 4., 8.), strict=True):
    targets.update({f"{side}_DETECT": 2, f"{side}_DETECT_DISTANCE": distance, f"{side}_DETECT_LATERAL": 3.5})
  frame = f.send(scene={"RF_DETECT": 7, "RF_DETECT_DISTANCE": 12.}, animation=targets, corners=1)[0x162]
  assert [frame[s + "_DETECT"] for s in sides] == [1, 7, 1, 1]
  assert [frame[s + "_DETECT_DISTANCE"] for s in sides] == [170, 120, 40, 80]
  assert f.send(scene={}, animation=targets, corners=0)[0x162]["LR_DETECT"] == 0
  for change in ({"LR_DETECT": 4}, {"LR_DETECT_DISTANCE": 24.9}, {"LR_DETECT_LATERAL": 0.}):
    assert f.send(scene={}, animation=targets | change, corners=1)[0x162]["LR_DETECT"] == 0
  f.state.cp_cam.ts_nanos["ADRV_0x1ea"]["COUNTER"] = f.now - 150_000_001
  assert all(f.send(scene={}, corners=1)[0x162][s + "_DETECT"] == 0 for s in sides)


def test_sorento_mirrors_physical_bsd_per_side_without_inventing_positions(sorento_cluster):
  f = sorento_cluster
  name = "BLINDSPOTS_REAR_CORNERS"
  f.state.cp_bsm = CANParser("hyundai_canfd_generated", [(name, 20)], 0)
  packer = CANPacker("hyundai_canfd_generated")
  for left, right in ((0, 1), (1, 1), (1, 0), (0, 0)):
    packet = packer.make_can_msg(name, 0, {"INDICATOR_LEFT_TWO": left, "INDICATOR_RIGHT_TWO": right})
    f.state.cp_bsm.update([f.now, [packet]])
    frames = f.send(hud={}, scene={})
    assert (frames[0x161]["BCA_LEFT"], frames[0x161]["BCA_RIGHT"]) == (left, right)
    assert frames[0x162]["LR_DETECT"] == frames[0x162]["RR_DETECT"] == 0
  assert f.send(hud={"BCA_RIGHT": 2})[0x161]["BCA_RIGHT"] == 2
  f.state.cp_bsm.update([f.now, [packer.make_can_msg(name, 0, {"INDICATOR_RIGHT_TWO": 1})]])
  f.state.cp_bsm.ts_nanos[name] = {"COUNTER": f.now - 150_000_001}
  assert f.send(hud={})[0x161]["BCA_RIGHT"] == 0


def test_sorento_green_center_requires_active_centering_and_two_observed_boundaries(sorento_cluster):
  f = sorento_cluster
  f.control.hudControl.leftLaneVisible = f.control.hudControl.rightLaneVisible = True
  f.model.laneLineProbs = [0., .9, .85, 0.]
  assert f.send(hud={})[0x161]["CENTERLINE"] == 1
  assert f.send(hud={"BACKGROUND": 6})[0x161]["CENTERLINE"] == 0
  assert f.send(hud={"CENTERLINE": 3})[0x161]["CENTERLINE"] == 3
  f.control.latActive = False
  assert f.send(hud={})[0x161]["CENTERLINE"] == 0
  f.control.latActive = True
  f.model.laneLineProbs = [0., .9, .2, 0.]
  assert f.send(hud={})[0x161]["CENTERLINE"] == 0
  f.model.laneLineProbs = [0., .9, .85, 0.]
  f.model.timestampEof -= 250_000_001
  assert f.send(hud={})[0x161]["CENTERLINE"] == 0


@pytest.mark.parametrize("blocked", ["leftBlindspot", "rightBlinker", "steeringPressed", "stockAeb", "cruiseCancelState", "stale_model"])
def test_sorento_check_surroundings_releases_on_interruption(sorento_cluster, blocked):
  f = sorento_cluster
  f.model.meta.laneChangeState, f.model.meta.laneChangeDirection = "preLaneChange", "left"
  f.state.out.leftBlinker = True
  assert f.send(hud={})[0x161]["ALERTS_3"] == 18
  if blocked == "stale_model":
    f.model.timestampEof -= 250_000_001
  else:
    setattr(f.state.out, blocked, True)
  assert f.send(hud={})[0x161]["ALERTS_3"] == 0


def test_sorento_navigation_requires_current_posted_limit_from_selected_source():
  from openpilot.cereal import log
  from opendbc.car.hyundai.cluster_indicators import sorento_road_limit_kph
  class Services(dict):
    pass
  now = 5_000_000_000
  nav = log.NavInstruction.new_message(carrotSource="native", carrotSourceMonoTime=now, speedLimit=50 / 3.6)
  navi = log.Event.new_message().init("carrotNavi")
  navi.schemaVersion, navi.connected, navi.sessionId = 1, True, "test"
  speed = navi.speed
  speed.meta.present, speed.meta.receivedMonoTimeNanos = True, now
  speed.roadLimitValid, speed.roadLimitKph = True, 60
  sm = Services(navInstructionCarrot=nav, carrotNavi=navi)
  sm.logMonoTime, sm.valid, sm.alive = dict.fromkeys(sm, now), dict.fromkeys(sm, True), dict.fromkeys(sm, True)
  assert sorento_road_limit_kph(sm, now) == 50
  nav.carrotSource = "external"
  assert sorento_road_limit_kph(sm, now) == 60
  speed.roadLimitValid = False
  speed.sdiPresent, speed.sdiSpeedLimitKph = True, 70
  assert sorento_road_limit_kph(sm, now) == 0
  speed.roadLimitValid = True
  for stamp in (0, now+1, now-2_000_000_000):
    speed.meta.receivedMonoTimeNanos = stamp
    assert sorento_road_limit_kph(sm, now) == 0
  nav.carrotSource = "native"
  assert sorento_road_limit_kph(sm, now+2_000_000_000) == 0
  sm.valid["navInstructionCarrot"] = False
  assert sorento_road_limit_kph(sm, now) == 0
  # A live idle selector publishes an invalid, empty instruction. A connected
  # phone can still send an explicitly observed road limit without a route.
  nav.carrotSource, nav.carrotSourceMonoTime = "unknown", 0
  speed.meta.receivedMonoTimeNanos = now
  assert sorento_road_limit_kph(sm, now) == 60
  navi.connected = False
  assert sorento_road_limit_kph(sm, now) == 0
  navi.connected = True
  speed.roadLimitValid = False
  assert sorento_road_limit_kph(sm, now) == 0
  speed.roadLimitValid = True
  sm.logMonoTime["navInstructionCarrot"] = now - 2_000_000_000
  assert sorento_road_limit_kph(sm, now) == 0


def test_sorento_camera_lane_measurement_is_optional_and_display_only():
  from opendbc.car import Bus
  from opendbc.car.hyundai.carstate import CarState
  cp = structs.CarParams(carFingerprint=hyundaicanfd.CAR.KIA_SORENTO_2024, flags=int(HyundaiFlags.CAMERA_SCC))
  parser_config = SimpleNamespace(ev6_accelerator_gear=False)
  cam = CarState.get_can_parsers_canfd(parser_config, cp)[Bus.cam]
  state = cam.message_states[0x1b5]
  assert state.ignore_alive and state.ignore_counter
  assert 0x1b5 not in cam.dat
  cp.carFingerprint = hyundaicanfd.CAR.KIA_EV9
  cp.flags = int(HyundaiFlags.CANFD | HyundaiFlags.ANGLE_CONTROL)
  state = CarState.get_can_parsers_canfd(parser_config, cp)[Bus.cam].message_states[0x1b5]
  assert state.ignore_alive and state.ignore_counter
  cp.carFingerprint = hyundaicanfd.CAR.KIA_EV6
  assert 0x1b5 not in CarState.get_can_parsers_canfd(parser_config, cp)[Bus.cam].addresses

@pytest.mark.parametrize('enabled,active', [(False, True), (True, False), (True, True), (False, False)])
def test_ev9_camera_lfa_follows_lateral_only(enabled, active):
  # Compare against the same angle packet with matching cruise/lateral status.
  # No steering command, authority, mode, counter or reserved field may change.
  def pack(cruise, platform):
    packer = CANPacker('hyundai_canfd_generated')
    cp = SimpleNamespace(carFingerprint=platform, flags=HyundaiFlags.CANFD | HyundaiFlags.ANGLE_CONTROL)
    messages = hyundaicanfd.create_steering_messages(packer, cp, SimpleNamespace(ECAN=0), cruise, active, 0, 5., 12, True)
    assert len(messages) == 1
    addr, data, bus = messages[0]
    assert (addr, bus) == (0x12a, 0)
    assert int.from_bytes(data[:2], 'little') == hyundaicanfd.hkg_can_fd_checksum(addr, None, data)
    return data, get_raw_value(data, packer.dbc.addr_to_msg[addr].sigs['LKA_ICON'])

  ev9, icon = pack(enabled, hyundaicanfd.CAR.KIA_EV9)
  assert icon == (2 if active else 1)
  assert ev9 == pack(active, hyundaicanfd.CAR.KIA_EV6_PE)[0]
  assert pack(enabled, hyundaicanfd.CAR.KIA_EV6_PE)[1] == (2 if enabled else 1)


@pytest.fixture
def ev9_cluster(sorento_cluster):
  f = sorento_cluster
  f.cp.carFingerprint = hyundaicanfd.CAR.KIA_EV9
  f.cp.flags |= HyundaiFlags.CANFD | HyundaiFlags.ANGLE_CONTROL
  f.control.enabled = False
  f.model.laneLineProbs = [0., .8, .7, 0.]
  return f


def test_ev9_normal_camera_controller(ev9_cluster, monkeypatch):
  from opendbc.car.hyundai.tests.test_steering_handover_controller import setup_controller
  f = ev9_cluster
  f.send(hud={})
  cp = structs.CarParams(carFingerprint=f.cp.carFingerprint, flags=int(HyundaiFlags.CANFD | HyundaiFlags.ANGLE_CONTROL),
                         wheelbase=3.1, steerRatio=16.02, steerControlType="angle")
  cluster = hyundaicanfd.create_lfahda_cluster
  controller, cs, cc, _ = setup_controller(monkeypatch, camera=False, cp_override=cp)
  monkeypatch.setattr(hyundaicanfd, "create_lfahda_cluster", cluster)
  cs.out, cs.cp_cam, cs.adrv_0x161 = f.state.out, f.state.cp_cam, f.state.adrv_0x161
  cs.modelV2 = f.model
  cs.lfahda_cluster = {"COUNTER": 0, "HDA_InfoPUDis": 0, "HDA_InfoPUDis1": 0}
  cc.enabled = False
  for age in (0, 150_000_001):
    controller.frame = 5 if age else 0
    if age:
      cc.hudControl.driverMonitoringAlert = 3
    _, messages = controller.update(cc.as_reader(), cs, f.now + age)
    for addr, key, expected in ((0x12a, "LKA_ICON", 2), (0x1e0, "HDA_LFA_SymSta", 2), (0x161, "LFA_ICON", 2)):
      frames = [data for a, data, bus in messages if a == addr and bus == 0]
      if age and addr == 0x161:
        assert not frames
        continue
      assert len(frames) == 1
      sigs = controller.packer.dbc.addr_to_msg[addr].sigs
      assert get_raw_value(frames[0], sigs[key]) == expected
      if addr == 0x1e0:
        assert get_raw_value(frames[0], sigs["HDA_CntrlModSta"]) == 0
      if age and addr == 0x1e0:
        assert get_raw_value(frames[0], sigs["HDA_InfoPUDis"]) == 5


def test_ev9_camera_standby_and_fault(ev9_cluster):
  f = ev9_cluster
  f.state.out.latEnabled = True
  f.control.latActive = False
  assert f.send(hud={})[0x161]["LFA_ICON"] == 1
  f.control.latActive = True
  f.state.out.steerFaultTemporary = True
  assert f.send()[0x161]["LFA_ICON"] == 0
  f.state.out.canTimeout = True
  assert 0x161 not in f.send()


def test_ev9_camera_observations(ev9_cluster):
  f = ev9_cluster
  hud = f.send(hud={"NAV_ICON": 1})[0x161]
  assert (hud["LFA_ICON"], hud["LKA_ICON"], hud["NAV_ICON"]) == (2, 4, 1)
  assert (hud["CENTERLINE"], hud["LANELINE_LEFT"], hud["LANELINE_RIGHT"]) == (1, 2, 2)
  assert not any(hud[k] for k in ("HDA_ICON", "SETSPEED", "TARGET", "DISTANCE"))
  f.state.out.rightBlinker = True
  f.model.timestampEof -= 250_000_001
  hud = f.send()[0x161]
  assert hud["LCA_RIGHT_ARROW"] == 1
  assert not any(hud[k] for k in ("CENTERLINE", "LANELINE_LEFT", "LANELINE_RIGHT"))
  assert 0x161 not in f.send(age=150_000_001)


def test_ev9_camera_warning_priority(ev9_cluster):
  f = ev9_cluster
  f.control.hudControl.driverMonitoringAlert = 3
  stock = dict(LKA_ICON=1, ALERTS_2=7, SOUNDS_2=2, BACKGROUND=6, LANELINE_RIGHT=4, DAW_ICON=1)
  hud = f.send(hud=stock)[0x161]
  assert all(hud[k] == v for k, v in stock.items())
  assert hud["CENTERLINE"] == 0
  hud = f.send(hud={})[0x161]
  assert (hud["ALERTS_2"], hud["SOUNDS_2"]) == (2, 3)


def test_ev9_camera_longitudinal(ev9_cluster):
  from openpilot.cereal import log
  f = ev9_cluster
  radar = f.state.radarState = log.RadarState.new_message(mdMonoTime=f.now)
  radar.leadOne.status, radar.leadOne.dRel = True, 20.
  h = f.control.hudControl
  h.speedVisible, h.setSpeed, h.leadDistanceBars, h.leadVisible = True, 20., 3, True
  assert f.send(hud={})[0x161]["TARGET"] == 0
  f.control.enabled = f.control.longActive = True
  hud = f.send()[0x161]
  assert (hud["vSetDis"], hud["DISTANCE"], hud["TARGET"]) == (72, 3, 1)
  radar.mdMonoTime -= 250_000_001
  assert f.send()[0x161]["TARGET"] == 0


def test_ev9_ccnc_scene_requires_live_camera_scc(ev9_cluster):
  from openpilot.cereal import log
  f = ev9_cluster
  radar = f.state.radarState = log.RadarState.new_message(mdMonoTime=f.now)
  radar.leadOne.status, radar.leadOne.dRel = True, 24.
  lead = radar.init("leadsLeft", 1)[0]
  lead.status, lead.radar, lead.dRel, lead.yRel = True, True, 18., 3.
  f.state.cluster_road_limit_kph = 90
  assert 0x162 not in f.send()
  scene = f.send(scene=dict(RF_DETECT=7, RF_DETECT_DISTANCE=13., SPEEDLIMIT=60))[0x162]
  assert (scene["FF_DETECT"], scene["LF_DETECT"], scene["RF_DETECT"], scene["SPEEDLIMIT"]) == (1, 1, 7, 60)
  radar.mdMonoTime -= 250_000_001
  scene = f.send(scene={"FF_DETECT": 9, "FAULT_HDA": 1})[0x162]
  assert (scene["FF_DETECT"], scene["LF_DETECT"], scene["FAULT_HDA"], scene["SPEEDLIMIT"]) == (9, 0, 1, 0)
  assert 0x162 not in f.send(age=150_000_001)
  f.cp.flags &= ~HyundaiFlags.CAMERA_SCC
  assert 0x162 not in f.send(scene={})


def test_ev9_ecu_harness_excluded(ev9_cluster):
  cp = ev9_cluster.cp
  cp.flags |= HyundaiFlags.CANFD_HDA2
  assert not hyundaicanfd.ev9_camera_cluster(cp)
  assert not hyundaicanfd.has_hda2_cluster(cp)
  cp.flags &= ~HyundaiFlags.CAMERA_SCC
  assert hyundaicanfd.has_hda2_cluster(cp)
  cp.openpilotLongitudinalControl = False
  assert not hyundaicanfd.has_hda2_cluster(cp)


@pytest.mark.parametrize("side,check", [("left", 1), ("right", 2)])
def test_ev9_ccnc_animation_cycle(ev9_cluster, side, check):
  f = ev9_cluster
  edge = side.upper()
  f.model.meta.laneChangeDirection = side
  setattr(f.state.out, side + "Blinker", True)
  f.model.meta.laneChangeState = "preLaneChange"
  stock = dict(LANELINE_LEFT_POSITION=15, LANELINE_RIGHT_POSITION=15)
  lanes = dict(LEFT_POSITION=-1.2, RIGHT_POSITION=2.4, LEFT_QUAL=2, RIGHT_QUAL=3)
  frames = f.send(hud=stock, lanes=lanes, animation={})
  hud = frames[0x161]
  assert (hud["BACKGROUND"], hud["CAR_CIRCLE"], hud["LCA_" + edge + "_ARROW"]) == (3, 0, 1)
  assert (hud["LANELINE_LEFT_POSITION"], hud["LANELINE_RIGHT_POSITION"]) == (10, 20)
  assert frames[0x1ea]["LANE_CHANGING"] == check and not hud["LANE_" + edge]
  assert not (frames[0x1ea]["LEFT_BLINK_HOLD"] or frames[0x1ea]["RIGHT_BLINK_HOLD"])
  setattr(f.state.out, side + "Blinker", False)
  for phase in ("laneChangeStarting", "laneChangeFinishing"):
    f.model.meta.laneChangeState = phase
    frames = f.send(hud=stock, lanes=lanes, lane_age=150_000_001)
    assert frames[0x161]["LANELINE_LEFT_POSITION"] == 15
    assert frames[0x161]["LANE_" + edge] == 1 and not frames[0x161]["CENTERLINE"]
    assert frames[0x1ea]["LANE_CHANGING"] == check + 2
  setattr(f.state.out, side + "Blindspot", True)
  assert f.send()[0x1ea]["LANE_CHANGING"] == 0
  setattr(f.state.out, side + "Blindspot", False)
  assert f.send(hud={"BACKGROUND": 6})[0x1ea]["LANE_CHANGING"] == 0
  assert f.send(hud={}, animation={"HDA_MODE2": 5})[0x1ea]["LANE_CHANGING"] == 0
  f.model.timestampEof -= 250_000_001
  assert f.send(animation={})[0x1ea]["LANE_CHANGING"] == 0
  f.model.timestampEof = f.now
  f.model.meta.laneChangeState = "off"
  f.control.enabled = f.control.longActive = True
  frames = f.send()
  assert (frames[0x161]["BACKGROUND"], frames[0x161]["CAR_CIRCLE"], frames[0x1ea]["LANE_CHANGING"]) == (1, 1, 0)
  assert f.send(animation={"LANE_CHANGING": 4})[0x1ea]["LANE_CHANGING"] == 4
  assert f.send(age=150_000_001)[0x1ea]["LANE_CHANGING"] == 0


@pytest.mark.parametrize("enabled,active", [(False, True), (True, False), (True, True), (False, False)])
def test_ev9_adas_stock_cruise_icon_only(enabled, active):
  flags = HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2 | HyundaiFlags.CANFD_HDA2_ALT_STEERING | HyundaiFlags.ANGLE_CONTROL | HyundaiFlags.EV
  cp = SimpleNamespace(carFingerprint=hyundaicanfd.CAR.KIA_EV9, flags=flags, openpilotLongitudinalControl=False, pcmCruise=True)
  bus = SimpleNamespace(ACAN=0, ECAN=1)
  assert not hyundaicanfd.ev9_camera_cluster(cp)

  def send():
    packer = CANPacker("hyundai_canfd_generated")
    frames = hyundaicanfd.create_steering_messages(packer, cp, bus, enabled, active, 0, 4., 17, True)
    (addr, data, src), = frames
    assert (addr, src, len(data)) == (0x110, 0, 32)
    assert int.from_bytes(data[:2], "little") == hyundaicanfd.hkg_can_fd_checksum(addr, None, data)
    return data, get_raw_value(data, packer.dbc.addr_to_msg[addr].sigs["LKA_ICON"])

  data, icon = send()
  assert icon == (2 if active else 1)
  cp.carFingerprint = hyundaicanfd.CAR.KIA_EV6_PE
  baseline, other_icon = send()
  assert other_icon == (2 if enabled else 1)
  assert data[2:4] == baseline[2:4] and data[5:] == baseline[5:]
  assert (data[4] ^ baseline[4]) & 0x3f == 0
