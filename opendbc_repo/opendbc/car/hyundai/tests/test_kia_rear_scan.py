import math
import struct
from types import SimpleNamespace as NS

import pytest

from opendbc.can import CANPacker, CANParser
from opendbc.can.parser import get_raw_value
from opendbc.car import structs
from opendbc.car.hyundai import hyundaicanfd as hkg
from opendbc.car.hyundai.rear_scan import MS, OFFSETS, RearScanTracker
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


def points(tracker, batch, **kwargs):
  tracker.update([batch])
  ret = structs.RadarData(**kwargs)
  tracker.publish(ret, 12.)
  return list(ret.displayPoints)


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
def test_display_only_after_regular_radar_publication(monkeypatch, camera):
  radar = make_radar(monkeypatch, corner=True, camera=camera)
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
  assert make_radar(monkeypatch, corner=False).rear_scan is None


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
