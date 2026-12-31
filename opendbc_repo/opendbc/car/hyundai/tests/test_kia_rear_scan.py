import math
import struct
from types import SimpleNamespace as NS

import pytest

from opendbc.can import CANPacker, CANParser
from opendbc.can.parser import get_raw_value
from opendbc.car import structs
from opendbc.car.hyundai import hyundaicanfd as hkg
from opendbc.car.hyundai.rear_scan import MS, OFFSETS, RearScanTracker, is_rear_scan, is_surround
from opendbc.car.hyundai.tests.test_hda2_raw_radar import make_radar
from opendbc.car.hyundai.values import CAR, HyundaiFlags, kia_hda2

START = 1000 * MS


def frame(addr, data, bus):
  data[:2] = hkg.hkg_can_fd_checksum(addr, None, data).to_bytes(2, "little")
  return addr, bytes(data), bus


def cycle(i, slot=9, *, raw=240, sides=(0, 1), bcw=0x41, acan=0, ecan=1, lone=False, code=1):
  warning = bytearray(24)
  warning[2:5] = bytes((i % 256, bcw & 0xc0, bcw & 3))
  frames = [frame(0x1ba, warning, ecan)]
  for side in sides:
    for j in range(7):
      data = bytearray(32)
      data[2] = i % 256
      for cell in range(slot, slot + (1 if lone else 2)):
        if cell // 7 == j:
          struct.pack_into('<HBB', data, OFFSETS[cell % 7], raw, code, 2)
      frames.append(frame((0x270, 0x288)[side] + j, data, acan))
  return START + i * 50 * MS, frames


def display_points(tracker, batch, *, speed=12., **kwargs):
  tracker.update([batch])
  ret = structs.RadarData(**kwargs)
  tracker.publish(ret, speed)
  return list(ret.displayPoints)


def points(tracker, batch, **kwargs):
  # The two side slots shared with the factory cluster. Vehicles behind are checked separately below.
  return [p for p in display_points(tracker, batch, **kwargs) if not is_surround(p)]


def object_frame(counter, identity, x, y, vx, *, address=0x279, bus=0):
  value = counter % 256 << 16 | identity << 24
  for number, start, width in ((x, 64, 12), (y, 76, 11), (vx, 87, 11)):
    value |= (round(number * 10) & ((1 << width) - 1)) << start
  return frame(address, bytearray(value.to_bytes(24, 'little')), bus)


@pytest.mark.parametrize("acan,ecan", [(0, 1), (1, 0), (4, 5)])
def test_ev6_rear_object_list_prefers_measured_position_and_keeps_control_points(acan, ecan):
  tracker = RearScanTracker(acan, ecan, ev6=True)
  t, batch = cycle(0, acan=acan, ecan=ecan)
  batch.extend([object_frame(0, 12, -18.3, 3.2, 2.5, bus=acan),
                object_frame(0, 18, -22.8, -3.4, .1, address=0x27a, bus=acan)])
  tracker.update([(t, batch)])
  ret = structs.RadarData(points=[dict(trackId=32, dRel=18., measured=True)])
  tracker.publish(ret, 12.)
  assert [p.trackId for p in ret.points] == [32]
  _, left, right = ret.displayPoints
  assert (left.trackId, right.trackId) == (2000, 2001)
  assert (left.dRel, left.yRel, left.vRel, right.dRel, right.yRel, right.vRel) == pytest.approx((-18.3, 3.2, 2.5, -22.8, -3.4, .1))


@pytest.mark.parametrize("fault", ["other_side", "wrong_bus", "crc", "wrong_length", "no_bcw", "other_car", "ambiguous", "non_ev6", "static_list"])
def test_ev6_rear_object_list_does_not_show_unconfirmed_contacts(fault):
  tracker = RearScanTracker(0, 1, ev6=fault != 'non_ev6')
  for i in range(5):
    t, batch = cycle(i, sides=(), bcw={'no_bcw': 0, 'other_side': 1, 'ambiguous': 192}.get(fault, 64))
    if fault == 'other_car' and i > 0:
      _, batch = cycle(i, sides=(), bcw=0)
    address, data, bus = object_frame(i, 12 if i == 0 else 13, -18.3, 3.2, 2.5,
                                      address=0x280 if fault == 'static_list' else 0x279, bus=2 if fault == 'wrong_bus' else 0)
    if fault == 'crc':
      data = bytes([data[0] ^ 1]) + data[1:]
    if fault == 'wrong_length':
      data = data[:-1]
    ps = points(tracker, (t, batch+[(address, data, bus)]))
    assert bool(ps) == (fault == 'other_car' and i == 0)


def test_ev6_rear_object_list_locks_identity_and_expires():
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(8):
    t, batch = cycle(i, sides=())
    batch.append(object_frame(i, 12, -9, 3, 2))
    if i >= 1:
      batch.append(object_frame(i, 13, -5, 3, 2, address=0x27a))
    assert points(tracker, (t, batch))[0].dRel == pytest.approx(-9 if i < 5 else -5)
  # Object 12 cannot take over when BCW has dropped, even with the same ID
  # as the original contact. A counter stuck on object 13 eventually expires.
  for i in range(8, 13):
    t, batch = cycle(i, sides=(), bcw=0)
    batch.extend([object_frame(i, 12, -9, 3, 2), object_frame(7, 13, -5, 3, 2, address=0x27a)])
    ps = points(tracker, (t, batch))
    assert [p.dRel for p in ps] == ([-5.] if i < 11 else [])


@pytest.mark.parametrize("speed,bcw,expected", [(0., 0, True), (1.99, 0, True), (-1.99, 0, True),
                                               (2., 0, False), (-2., 0, False), (0., 192, False)])
def test_ev6_stopped_objects_need_300_ms_of_measurements(speed, bcw, expected):
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(10):
    t, batch = cycle(i, sides=(), bcw=bcw)
    batch.append(object_frame(i, 12, -8., 3.2, .2))
    assert bool(points(tracker, (t, batch), speed=speed)) == (expected and i >= 6)
  t, batch = cycle(10, sides=(), bcw=0)
  batch.append(object_frame(10, 12, -8., 3.2, .2))
  assert not points(tracker, (t, batch), speed=2.)


@pytest.mark.parametrize("counter_fault", ["stuck", "reused_id", "crc", "missing_bcw"])
def test_ev6_stopped_stale_or_inconsistent_objects_never_confirm(counter_fault):
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(12):
    t, batch = cycle(i, sides=(), bcw=0)
    if counter_fault == "missing_bcw":
      batch = []
    addr, data, bus = object_frame(0 if counter_fault == "stuck" else i, 12,
                                  -20. if counter_fault == "reused_id" and i % 2 else -8., 3.2, .2)
    if counter_fault == "crc":
      data = bytes([data[0] ^ 1]) + data[1:]
    assert not points(tracker, (t, batch + [(addr, data, bus)]), speed=0.)


@pytest.mark.parametrize("platform", [CAR.KIA_EV6_PE, CAR.KIA_EV9, CAR.KIA_SORENTO_2024])
@pytest.mark.parametrize("camera", [False, True])
@pytest.mark.parametrize("case", ["complete", "partial", "mixed_counter", "wrong_bus", "bad_crc"])
def test_hda2_adapts_to_verified_object_list(monkeypatch, platform, camera, case):
  radar = make_radar(monkeypatch, platform=platform, camera=camera)
  tracker = radar.rear_scan
  assert tracker.object_list and not tracker.ev6 and not radar.corner_objects_available
  acan, ecan = int(camera), int(not camera)
  assert (tracker.acan, tracker.ecan) == (acan, ecan)
  for i in range(10):
    t, batch = cycle(i, sides=(), bcw=0, ecan=ecan)
    for j, address in enumerate(range(0x279, 0x27f if case == "partial" else 0x280)):
      x, y = (-8., 3.1) if j == 0 else ((-6., -3.8) if j == 1 else (0., 0.))
      addr, data, bus = object_frame(i + int(case == "mixed_counter" and j == 6), j, x, y, .2,
                                    address=address, bus=ecan if case == "wrong_bus" else acan)
      if case == "bad_crc" and j == 6:
        data = bytes([data[0] ^ 1]) + data[1:]
      batch.append((addr, data, bus))
    tracker.update([(t, batch)])
    result = structs.RadarData()
    tracker.publish(result, 0.)
    assert not result.points
    assert [p.trackId for p in result.displayPoints] == ([2000, 2001] if case == "complete" and i >= 6 else [])


def test_rear_object_adaptation_scope(monkeypatch):
  assert make_radar(monkeypatch, platform=CAR.KIA_EV9, hda2=False).rear_scan is None
  assert make_radar(monkeypatch, platform=CAR.HYUNDAI_IONIQ_5).rear_scan is None
  assert not make_radar(monkeypatch, platform=CAR.KIA_CARNIVAL_4TH_GEN).rear_scan.object_list


@pytest.mark.parametrize("acan,ecan", [(0, 1), (1, 0), (4, 5)])
def test_scan_pair_crosses_frame_boundary_and_moves_to_front(acan, ecan):
  tracker = RearScanTracker(acan, ecan)
  for i in range(3):
    ps = points(tracker, cycle(i, slot=6, acan=acan, ecan=ecan))
    assert len(ps) == (2 if i == 2 else 0)
  assert [(p.trackId, p.yRel > 0, p.dRel < 0) for p in ps] == [(2000, True, True), (2001, False, True)]
  for i in range(3, 24):
    ps = points(tracker, cycle(i, slot=i+4, acan=acan, ecan=ecan))
    assert len(ps) == 2 and all(math.isfinite(p.vRel) and abs(p.vRel) <= 15 for p in ps)
  assert all(p.dRel > 0 and p.vRel > 0 for p in ps)


@pytest.mark.parametrize("case", ["single", "no_bcw", "mixed", "missing", "checksum", "wrong_bus", "wrong_size",
                                  "code13", "mirror", "stuck", "bcw_crc", "ambiguous", "slow", "no_echo"])
def test_do_not_promote_unconfirmed_or_invalid_scans(case):
  tracker = RearScanTracker(0, 1)
  for i in range(6):
    t, batch = cycle(i, sides=(0,), bcw={"no_bcw": 0, "ambiguous": 192}.get(case, 64),
                     acan={"wrong_bus": 1, "mirror": 130}.get(case, 0), lone=case == "single",
                     code=13 if case == "code13" else 2, raw=8000 if case == "no_echo" else 240)
    if case == "mixed":
      batch[-1] = cycle(i+1, sides=(0,))[1][-1]
    elif case == "missing":
      batch.pop()
    elif case in ("checksum", "bcw_crc", "wrong_size"):
      idx = 0 if case == "bcw_crc" else 1
      a, d, b = batch[idx]
      batch[idx] = a, d[:-1] if case == "wrong_size" else bytes([d[0] ^ 1]) + d[1:], b
    elif case == "stuck":
      batch = cycle(0, sides=(0,))[1]
    elif case == "slow":
      tracker.update([(t, batch[:3])])
      t, batch = t + 26 * MS, batch[3:]
    assert not points(tracker, (t, batch))


@pytest.mark.parametrize('side,flag', [(0, 64), (1, 1)])
@pytest.mark.parametrize('delay,expected', [(0, True), (25, True), (26, False)])
def test_ev6_bcw_trailing_complete_scan(side, flag, delay, expected):
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(3):
    t, batch = cycle(i, bcw=flag)
    assert not points(tracker, (t, batch[1:]))
  ps = points(tracker, (t + delay*MS, batch[:1]))
  assert [p.trackId for p in ps] == ([2000 + side] if expected else [])


@pytest.mark.parametrize('case', ['same', 'range', 'sector', 'no_bcw', 'other_side', 'invalid', 'legacy'])
def test_ev6_single_return_can_only_bridge_a_confirmed_rear_track(case):
  tracker = RearScanTracker(0, 1, ev6=case != 'legacy')
  for i in range(3):
    ps = points(tracker, cycle(i))
  assert len(ps) == 2
  for i in range(3, 6):
    ps = points(tracker, cycle(i, lone=True, slot=11 if case == 'sector' else 9, raw=266 if case == 'range' else 240,
                               code=13 if case == 'invalid' else 1, bcw={'no_bcw': 0, 'other_side': 1}.get(case, 65)))
  assert [p.trackId for p in ps] == {'same': [2000, 2001], 'other_side': [2001]}.get(case, [])
  assert not points(tracker, cycle(7, lone=True))
  for i in range(8, 14):
    assert not points(tracker, cycle(i, lone=True))


def test_empty_input_and_stale_bcw_require_a_new_track():
  tracker = RearScanTracker(0, 1)
  for i in range(3):
    ps = points(tracker, cycle(i))
  assert len(ps) == 2
  tracker.update([])
  assert not points(tracker, cycle(3))
  assert not points(tracker, cycle(4))
  assert points(tracker, cycle(5))
  for i in range(6, 9):
    t, frames = cycle(i)
    tracker.update([(t, frames[1:])])
  assert not points(tracker, cycle(9))


@pytest.mark.parametrize('age', [0, 151 * MS, None])
def test_stale_native_corner_does_not_mask_fresh_sector_scan(age):
  tracker = RearScanTracker(0, 1)
  for i in range(24):
    ps = points(tracker, cycle(i, slot=6+i, sides=(0,)))
  assert ps[0].dRel > 1
  native = dict(radarSource='corner180', trackId=1100, dRel=ps[0].dRel, yRel=ps[0].yRel, measured=True)
  result = structs.RadarData(points=[native], hasCornerScanClock=True, cornerScanMonoTime=0 if age is None else tracker.last-age)
  tracker.publish(result, 12.)
  assert [p.trackId for p in result.points] == [1100]
  assert result.hasDisplayData == (age != 0)
  if age != 0:
    assert [p.trackId for p in result.displayPoints] == [1100, 2000]


@pytest.mark.parametrize('side', [0, 1])
def test_ev6_native_front_cannot_end_rear_slot_early(side):
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(3):
    ps = points(tracker, cycle(i, slot=19, sides=(side,)))
  assert -.99 < ps[0].dRel < 0.
  native = dict(radarSource='corner180', trackId=1100, dRel=1., yRel=ps[0].yRel, measured=True)
  result = structs.RadarData(points=[native], hasCornerScanClock=True, cornerScanMonoTime=tracker.last)
  tracker.publish(result, 10.)
  assert [p.trackId for p in result.points] == [1100]
  assert [p.trackId for p in result.displayPoints] == [2000+side]
  for i in range(3, 16):
    ps = points(tracker, cycle(i, slot=i+17, sides=(side,)))
  assert ps[0].dRel > 1.
  result.points[0].dRel = ps[0].dRel
  result.points[0].yRel = ps[0].yRel
  result.cornerScanMonoTime = tracker.last
  result.hasDisplayData = False
  tracker.publish(result, 10.)
  assert not result.hasDisplayData


def test_handoff_expires_and_fault_clears():
  tracker = RearScanTracker(0, 1)
  for i in range(3):
    ps = points(tracker, cycle(i, bcw=64))
  assert len(ps) == 1 and ps[0].trackId == 2000
  for i in range(3, 13):
    assert bool(points(tracker, cycle(i, bcw=0))) == (i < 11)
  assert points(tracker, cycle(13))
  assert not points(tracker, cycle(14), errors={'canError': True})
  assert not points(tracker, cycle(15))
  points(tracker, cycle(16))
  assert points(tracker, cycle(17))
  assert not points(tracker, (START + 20 * 50 * MS, []))
  assert not points(tracker, cycle(0))


@pytest.mark.parametrize("camera", [False, True])
@pytest.mark.parametrize("corner,scene", [(True, False), (False, None), (False, True)])
def test_display_only_after_regular_radar_publication(monkeypatch, camera, corner, scene):
  radar = make_radar(monkeypatch, corner=corner, camera=camera, scene=scene)
  assert radar.rear_scan.ev6
  if not corner:
    assert not radar.corner_objects_available
    assert radar.rcp_corner_objects_180 is radar.rcp_corner_objects is None
  acan, ecan = int(camera), int(not camera)
  assert (radar.rear_scan.acan, radar.rear_scan.ecan) == (acan, ecan)
  baseline = dict(trackId=5, dRel=22., yRel=.1, vRel=-1., radarSource='frontRadar', measured=True)
  monkeypatch.setattr(radar, "update", lambda _: structs.RadarData(points=[baseline]))
  radar.init_done = True
  radar.dt = .05
  radar.pts.clear()
  for i in range(3):
    batch = cycle(i, acan=acan, ecan=ecan)
    result = radar.update_carrot(10., 0., batch[0]*1e-9, [batch])
  assert [p.trackId for p in result.points] == [5]
  assert [p.trackId for p in result.displayPoints] == [5, 2000, 2001]
  assert not radar.pts and not radar.tracks
  monkeypatch.setattr(radar, 'update', lambda _: None)
  assert radar.update_carrot(10., 0., 1.15, [cycle(3, acan=acan, ecan=ecan)]) is None
  assert make_radar(monkeypatch, corner=False, scene=False).rear_scan is None


@pytest.mark.parametrize('car', [CAR.KIA_EV6, CAR.KIA_EV6_PE, CAR.KIA_EV9, CAR.KIA_SORENTO_2024, CAR.KIA_CARNIVAL_4TH_GEN])
def test_adas_existing_frame_only(car):
  cp = NS(carFingerprint=car, flags=HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2, openpilotLongitudinalControl=True)
  assert kia_hda2(cp)
  pack = CANPacker('hyundai_canfd_generated')
  parser = CANParser('hyundai_canfd_generated', [('ADRV_0x1ea', 20)], 1)
  orig = pack.make_can_msg('ADRV_0x1ea', 1, {'RR_DETECT': 2, 'RR_DETECT_DISTANCE': 8.})
  parser.update([START, [orig]])
  def send(slots):
    return hkg.create_adrv_messages(cp, CANPacker('hyundai_canfd_generated'), NS(ECAN=1, ACAN=0), 0, parser,
                                    now_nanos=START, scene_slots=slots)
  base = send({})
  if car != CAR.KIA_EV6:
    assert send({'LR': (4., 3., 'box')}) == base
  out = send({'LR': (5.2, 2.9, 'scan'), 'RR': (6., 3., 'scan')})
  assert [m for m in base if m[0] != 0x1ea] == [m for m in out if m[0] != 0x1ea]
  raw, = [d for a, d, b in out if a == 0x1ea]
  before, = [d for a, d, b in base if a == 0x1ea]
  for field, sig in pack.dbc.addr_to_msg[0x1ea].sigs.items():
    if field != "CHECKSUM" and not field.startswith('LR_DETECT'):
      assert get_raw_value(raw, sig) == get_raw_value(before, sig), field
  assert get_raw_value(raw, pack.dbc.addr_to_msg[0x1ea].sigs['LR_DETECT_DISTANCE']) == 52
  assert int.from_bytes(raw[:2], 'little') == hkg.hkg_can_fd_checksum(0x1ea, None, raw)
  mixed = {'LF': (8., 3., 'truck'), 'RF': (9., 3., 'box'), 'LR': (5., 3., 'scan'), 'RR': (6., 3., 'scan')}
  frames = send(mixed)
  assert [(a, b) for a, _, b in frames] == [(a, b) for a, _, b in base]
  assert not any(a in (0x27, 0x28) or 0x270 <= a <= 0x277 or 0x288 <= a <= 0x28f for a, _, _ in frames)
  raw, = [d for a, d, _ in frames if a == 0x1ea]
  sigs = pack.dbc.addr_to_msg[0x1ea].sigs
  assert [get_raw_value(raw, sigs[s+'_DETECT']) for s in ('LF', 'RF', 'LR')] == [1, 1, 1]
  for key in ('RR_DETECT', 'RR_DETECT_DISTANCE', 'RR_DETECT_LATERAL'):
    assert get_raw_value(raw, sigs[key]) == get_raw_value(before, sigs[key])
  assert [get_raw_value(raw, sigs[s+'_DETECT_DISTANCE']) for s in ('LF', 'RF', 'LR')] == [80, 90, 50]
  if car == CAR.KIA_EV6:
    parser = CANParser('hyundai_canfd_generated', [('ADRV_0x1ea', 20)], 1)
    raw, = [d for a, d, _ in send(mixed) if a == 0x1ea]
    assert [get_raw_value(raw, sigs[s+'_DETECT']) for s in mixed] == [1, 1, 1, 1]
  cp.flags = HyundaiFlags.CANFD
  assert not kia_hda2(cp)
  cp.flags |= HyundaiFlags.CANFD_HDA2
  cp.carFingerprint = CAR.HYUNDAI_IONIQ_5
  assert not kia_hda2(cp)


def steering_frame(i, degrees):
  data = bytearray(16)
  data[2], data[3:5] = i % 256, round(-10 * degrees).to_bytes(2, 'little', signed=True)
  return frame(0x125, data, 1)


def surround(tracker, i, *objects, second=(), steering=None, speed=20., bus=0, ts=None, **kwargs):
  """One cycle of both object lists without any blind-spot message."""
  frames = [] if steering is None else [steering_frame(i, steering)]
  for first, bank in ((0x279, objects), (0x241, second)):
    frames += [object_frame(i, *obj, address=first + j, bus=bus) for j, obj in enumerate(bank)]
    frames += [frame(first + j, bytearray((i % 256 << 16 | 0x7ff << 64).to_bytes(24, 'little')), bus) for j in range(len(bank), 15)]
  ret = display_points(tracker, (START + (i if ts is None else ts) * 50 * MS, frames), speed=speed, **kwargs)
  return {p.trackId: p for p in ret if is_surround(p)}


@pytest.mark.parametrize('ev6', [True, False])
def test_every_vehicle_behind_is_shown_without_a_blind_spot_warning(ev6):
  tracker = RearScanTracker(0, 1, ev6=ev6, object_list=True)
  for i in range(8):
    shown = surround(tracker, i, (4, -9., -.3, 1.), (4, -21., 3.1, 0.), (7, -14., -3.6, -2.), (8, 12., 0., 0.), (9, -65., 0., 0.))
  assert len(shown) == 3 and min(shown) >= 2100
  assert sorted((round(p.dRel, 1), round(p.yRel, 1)) for p in shown.values()) == [(-21., 3.4), (-14., -3.3), (-9., 0.)]
  assert all(p.measured and not is_rear_scan(p) for p in shown.values())


def test_vehicles_behind_never_reach_the_control_points():
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(8):
    surround(tracker, i, (4, -9., 0., 1.))
  result = structs.RadarData(points=[dict(trackId=32, dRel=18., measured=True)])
  tracker.publish(result, 20.)
  assert [p.trackId for p in result.points] == [32]
  assert [p.trackId for p in result.displayPoints] == [32, 2100]


def test_only_vehicles_are_shown_and_waiting_ones_stay():
  tracker = RearScanTracker(0, 1, ev6=True)
  rail, car, oncoming = (3, -8., 5., -20.), (4, -9., 0., 0.), (5, -12., 6., -40.)
  assert not surround(tracker, 0, rail, car, oncoming)  # nothing has driven yet
  for i in range(1, 8):
    shown = surround(tracker, i, rail, car, oncoming)
  number, = shown
  for i in range(8, 100):
    assert list(surround(tracker, i, (3, -8., 5., 0.), car, speed=0.)) == [number]
  fresh = RearScanTracker(0, 1, ev6=True)
  assert not surround(fresh, 0, car, speed=0.)  # standing since the start: cannot be told from a wall


def test_reused_radar_ids_are_different_vehicles():
  tracker = RearScanTracker(0, 1, ev6=True)
  near, far = (5, -10., 3., 0.), (5, -28., -3., 0.)
  for i in range(8):
    first = {round(p.dRel): n for n, p in surround(tracker, i, near, far).items()}
  second = {round(p.dRel): n for n, p in surround(tracker, 8, far, near).items()}
  assert first == second and len(set(first.values())) == 2
  for i in range(9, 17):
    third = surround(tracker, i, (5, -18., 0., 0.))
  assert third and not set(third) & set(first.values())


def test_vehicles_behind_end_with_their_data():
  tracker = RearScanTracker(0, 1, ev6=True)
  car = (4, -9., 0., 1.)
  def follow(start):
    for i in range(start, start + 8):
      shown = surround(tracker, i, car)
    return shown
  assert follow(0)
  assert not surround(tracker, 8, car, errors={'canError': True})
  assert follow(9)
  tracker.update([])
  result = structs.RadarData()
  tracker.publish(result, 20.)
  assert not result.hasDisplayData
  a, data, bus = object_frame(20, *car)
  for bad in ((a, data[:-1] + bytes([data[-1] ^ 1]), bus), (a, data, 1), (a, data[:8], bus)):
    assert not display_points(tracker, (START + 1000 * MS, [bad]))
    tracker.clear()


def test_unconfirmed_layout_is_not_used_on_other_cars():
  tracker = RearScanTracker(0, 1, object_list=True)
  for i in range(4):
    assert not display_points(tracker, (START + i * 50 * MS, [object_frame(i, 4, -9., 0., 1., address=0x280)]))
  tracker = RearScanTracker(0, 1)  # platform without the object list
  assert not surround(tracker, 0, (4, -9., 0., 1.))


def test_side_target_and_the_same_object_behind_are_one_vehicle():
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(8):
    t, batch = cycle(i)
    batch.extend([object_frame(i, 12, -8.3, 3.2, 2.5), object_frame(i, 18, -12.8, 0., .1, address=0x27a)])
    shown = display_points(tracker, (t, batch), speed=20.)
  assert [is_surround(p) for p in shown] == [False, False, True]  # the side targets of cycle() and the one behind
  assert shown[2].dRel == pytest.approx(-12.8)


def test_overtaking_vehicle_keeps_its_number_between_both_lists():
  tracker = RearScanTracker(0, 1, ev6=True)
  numbers, x = set(), -58.
  for i in range(110):
    car = (9, x, 3.2, 8.)
    # Far away only the second list has it, then both, close only the first one.
    shown = surround(tracker, i, *([(5, x + .4, 3., 8.)] if x > -20 else []), second=[car] if x < -12 else [])
    if i > 7:
      assert len(shown) == 1, (i, x)
      numbers |= set(shown)
    x += .4
  assert len(numbers) == 1


def test_parked_cars_are_no_vehicles_while_turning():
  speed, y, degrees = 8., 6., 110.
  turn = speed * degrees * math.radians(1) / (16. * 2.9)
  parked = (5, -6., y, -speed + turn * y)
  tracker = RearScanTracker(0, 1, ev6=True)
  assert abs(speed + parked[3]) > 1.5  # without the steering angle it seems to drive
  assert not any(surround(tracker, i, parked, steering=degrees, speed=speed) for i in range(60))
  tracker = RearScanTracker(0, 1, ev6=True)
  assert any(surround(tracker, i, parked, speed=speed) for i in range(60))


def test_vehicle_that_parks_is_dropped_once_we_drive_on():
  tracker = RearScanTracker(0, 1, ev6=True)
  for i in range(8):
    assert surround(tracker, i, (5, -9., 3., 0.)) or i < 6
  assert surround(tracker, 8, (5, -9., 3., -8.), speed=8.)
  assert not any(surround(tracker, i, (5, -9., 3., -8.), speed=8.) for i in range(50, 55))


@pytest.mark.parametrize('platform', [CAR.KIA_SORENTO_2024, CAR.KIA_SORENTO_4TH_GEN, CAR.KIA_SORENTO_HEV_4TH_GEN])
@pytest.mark.parametrize('bus', [0, 1, 2])
def test_sorento_without_hda2_shows_every_vehicle_behind(monkeypatch, platform, bus):
  tracker = make_radar(monkeypatch, platform=platform, hda2=False).rear_scan
  assert tracker.list_only and (tracker.acan, tracker.ecan) == (1, 0)
  for i in range(8):
    shown = surround(tracker, i, (4, -9., 3., 1.), (5, -21., 3.1, 0.), (7, -14., -3.6, -2.), bus=bus)
  assert len(shown) == (3 if bus < 2 else 0)  # two of them in one lane. The camera side only repeats messages
  # A blind-spot warning or sector returns never make a target for the factory cluster on these cars.
  t, batch = cycle(9, acan=tracker.acan, ecan=tracker.ecan)
  result = structs.RadarData()
  tracker.update([(t, batch)])
  tracker.publish(result, 20.)
  assert not result.points and not any(is_rear_scan(p) for p in result.displayPoints)


def test_sorento_without_the_list_stays_as_it_was(monkeypatch):
  tracker = make_radar(monkeypatch, platform=CAR.KIA_SORENTO_2024, hda2=False).rear_scan
  for i in range(8):
    frames = [object_frame(i, j, -9. - 5 * j, 3., 0., address=0x279 + j, bus=1) for j in range(5)]  # incomplete
    tracker.update([(START + i * 50 * MS, frames)])
  result = structs.RadarData()
  tracker.publish(result, 20.)
  assert not result.displayPoints and not result.hasDisplayData


def told(counter, identity, x, y, vx, *, state=2, speed=20., heading=0, guessed=False, address=0x279):
  """An object with what the radar says about its motion."""
  _, data, _ = object_frame(counter, identity, x, y, vx, address=address)
  value = int.from_bytes(data, 'little') | state << 58 | guessed << 61 | round(speed * 10) << 128 | (heading & 0x1ff) << 138
  return frame(address, bytearray(value.to_bytes(24, 'little')), 0)


def test_real_object_with_speed_and_heading():
  from opendbc.car.hyundai.rear_scan import _decode_object, motion
  # an oncoming car next to us, recorded by andy741217 on 2026-12-23
  obj = _decode_object(bytes.fromhex('f45948a700590269f45f05d503f01f0013d0c292a20a0000'), START)
  assert (obj.identity, round(obj.x, 1), round(obj.y, 1), round(obj.vx, 1)) == (39, -1.2, 8.5, -8.6)
  assert obj.speed == pytest.approx(1.9) and abs(math.degrees(obj.heading)) == pytest.approx(180) and motion(obj) == 'oncoming'


def publish(tracker, count, make, speed=20.):
  for i in range(count):
    t, batch = cycle(i, sides=(), bcw=0)
    tracker.update([(t, batch + make(i))])
    ret = structs.RadarData()
    tracker.publish(ret, speed)
  return ret


def test_vehicles_up_to_100_m_are_told_apart_from_the_display():
  tracker = RearScanTracker(0, 1, ev6=True)
  ret = publish(tracker, 4, lambda i: [told(i, 5, -80 + i * .4, 3.2, 8., speed=28.), told(i, 6, -30, -3.2, 0., speed=20., address=0x27a)])
  assert sorted(round(p.dRel) for p in ret.behind) == [-79, -30]
  assert [round(p.dRel) for p in ret.displayPoints] == [-30] and not ret.points and not ret.standing
  far = min(ret.behind, key=lambda p: p.dRel)
  assert str(far.motion) == 'ahead' and far.vRel == pytest.approx(8.)


def test_what_stands_is_never_a_vehicle():
  tracker = RearScanTracker(0, 1, ev6=True)
  ret = publish(tracker, 12, lambda i: [told(i, 5, 4. - i, 3.2, -20., state=1, speed=0.), told(i, 6, -5, .2, -20., state=1, speed=0., address=0x27a)])
  assert [str(p.motion) for p in ret.standing] == ['stands'] and not ret.behind and not ret.displayPoints
  other = RearScanTracker(0, 1, object_list=True)  # only checked on the EV6
  ret = publish(other, 4, lambda i: [told(i, 5, -8., 3.2, -20., state=1, speed=0.)])
  assert not ret.standing and not ret.behind
