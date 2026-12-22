import json
import unittest
from pathlib import Path
from types import SimpleNamespace as Obj

from openpilot.system.manager.ev6_research.radar_interface import RadarInterface, scan_v2
from openpilot.system.manager.ev6_research.rear_track import MS, TTL, SectorTrack
from tools.ev6.test_radar_pages import pages


def cycle(i, left=0, right=0, base=0x270, flag=2, skip=None, slot=20, bus=1):
  bcw = Obj(address=0x1ba, src=0, dat=bytes([0, 0, 0, left << 6, right])+bytes(19))
  frames = [bcw]
  for group in range(7):
    data = bytearray(32)
    for j, offset in enumerate((3, 8, 12, 16, 20, 24, 28)):
      sector = group*7+j
      if sector in (slot, slot+1):
        data[offset:offset+4] = bytes([250, 0, 4, flag])
    if group != skip:
      frames.append(Obj(address=base+group, dat=bytes(data), src=bus))
  return Obj(valid=True, logMonoTime=i*50*MS, can=frames)


class TestRearTrack(unittest.TestCase):
  def test_single_cue_continues_then_expires(self):
    radar, ui = RadarInterface(), pages.SpasMonitor()
    for i in range(9):
      event = cycle(i, left=int(i <= 2), slot=20+i)
      ui.observe_xy(radar.update(event))
      l, r = ui.samples(event.logMonoTime)[6:]
      self.assertFalse(r)
      if i < 2:
        self.assertFalse(l)
      elif i < 6:
        self.assertEqual(l, (pages.SectorCue(2.5, "dot"),))
      else:
        self.assertEqual(l, (pages.SectorCue(2.5, "follow", "front"),))
    self.assertTrue(ui.rear_markers(event.logMonoTime+TTL-1)[0])
    self.assertFalse(ui.rear_markers(event.logMonoTime+TTL)[0])

  def test_rear_sector_seed(self):
    # Sectors 0-13 (groups 0-1) seed a track directly behind, before side entry.
    radar = RadarInterface()
    payload = None
    for i in range(4):
      payload = radar.update(cycle(i, left=1, slot=8+i))
    doc = json.loads(payload)
    self.assertEqual(doc["rear_tracks"]["L"]["state"], "bcw")
    self.assertLess(doc["rear_tracks"]["L"]["slot"], 14)
    self.assertTrue(doc["bcw_sides"]["L"])
    self.assertFalse(doc["bcw_sides"]["R"])

  def test_side_and_quality(self):
    for kwargs, expected in ((dict(left=1), "dot"), (dict(right=2), "bcw"), (dict(right=3), "dot"),
                             (dict(flag=1), None), (dict(skip=4), None), (dict(bus=128), None)):
      radar, ui = RadarInterface(), pages.SpasMonitor()
      for i in range(4):
        event = cycle(i, base=0x288, **kwargs)
        ui.observe_xy(radar.update(event))
      l, r = ui.rear_markers(event.logMonoTime)
      self.assertFalse(l)
      self.assertEqual(r[0].state if r else None, expected)

  def test_dropout_never_refreshes_timestamp(self):
    radar, ui = RadarInterface(), pages.SpasMonitor()
    for i in range(8):
      event = cycle(i, left=1, flag=2 if i < 3 else 1)
      payload = radar.update(event)
      ui.observe_xy(payload)
      if i == 4:
        self.assertEqual(json.loads(payload)["rear_tracks"]["L"]["t"], 100*MS)
    self.assertEqual(ui.rear_markers(350*MS), ((), ()))
    ui.observe_xy(radar.update(cycle(0, left=1)))
    self.assertEqual(ui.rear_markers(0), ((), ()))

  def test_no_jump_and_no_permanent_latch(self):
    track = SectorTrack()
    for i in range(3):
      track.update(50*i*MS, [(400, 22)], 50*i*MS)
    for i in range(3, 13):
      t = 50*i*MS
      track.update(t, [(150, 14), (400, 22)], None)
      row = track.snapshot(t, None)
      self.assertEqual((row["raw"], row["slot"]), (400, 22))
      self.assertEqual(row["state"], "follow" if i < 11 else "dot")

  def test_stale_bcw_and_reacquisition(self):
    track = SectorTrack()
    for i in range(4):
      track.update(50*i*MS, [(300, 18)], 0 if i == 3 else None)
    self.assertEqual(track.snapshot(150*MS, 0)["state"], "dot")
    track.update(200*MS, [(300, 18)], 200*MS)
    self.assertEqual(track.snapshot(200*MS, 200*MS)["state"], "bcw")
    track.update(450*MS, [(300, 18)], None)
    self.assertIsNone(track.snapshot(450*MS, None))

  def test_follow_duration_bound(self):
    track = SectorTrack()
    for i in range(27):
      t = 50*i*MS
      track.update(t, [(200+i*10, 18)], t if i < 3 else None)
      if i >= 3:
        self.assertEqual(track.snapshot(t, None)["state"], "follow" if i < 26 else "dot")

  def test_invalid_and_legacy(self):
    ui = pages.SpasMonitor()
    for i in range(4):
      ui.observe(cycle(i, left=1))
    self.assertEqual(ui.rear_markers(150*MS), ((), ()))
    for bad in (None, {}, {"state": "bcw", "raw": 450, "t": 200*MS}, {"state": "dot", "raw": 8000, "t": 0}):
      ui.observe_xy(json.dumps(dict(schema="EV6_XY_V1", rows=[], rear_tracks={"L": bad})))
      self.assertEqual(ui.rear_markers(100*MS), ((), ()))

  def test_dbc(self):
    try:
      import cantools
    except ImportError:
      self.skipTest("cantools required for offline DBC cross-check")
    root = Path(__file__).resolve().parents[2] / "openpilot/system/manager/ev6_research"
    status = cantools.database.load_file(root / "ev6_rear_status.dbc", strict=True)
    bits = (255 << 139) | (31 << 152) | (2 << 160) | (107 << 163) | (63 << 172) | (1 << 184)
    got = status.decode_message(490, bits.to_bytes(32, "little"), decode_choices=False)
    for key, value in dict(LR_DETECT=2, RR_DETECT=1, LR_DETECT_DISTANCE=25.5, RR_DETECT_DISTANCE=10.7,
                           LR_DETECT_LATERAL=3.1, RR_DETECT_LATERAL=6.3).items():
      self.assertAlmostEqual(got[key], value)
    self.assertEqual(status.decode_message(442, cycle(0, 2, 1).can[0].dat),
                     dict(INDICATOR_LEFT_TWO=2, INDICATOR_RIGHT_TWO=1))
    db = cantools.database.load_file(root / "ev6_scan_v2.dbc", strict=True)
    self.assertEqual(len(db.messages), 16)
    for m in db.messages:
      data = bytes(range(32))
      values = m.decode(data)
      for j, (r, c, f) in enumerate(scan_v2(data), (m.frame_id % 8)*7):
        self.assertAlmostEqual(values[f"RANGE_EST_{j:02}"], r/100)
        self.assertEqual((values[f"CODE_{j:02}"], values[f"FLAG_{j:02}"]), (c, f))
