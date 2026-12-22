import math
import struct
import unittest
from pathlib import Path

from openpilot.system.manager.ev6_research.radar_interface import RadarInterface
from openpilot.system.manager.ev6_research.sector_geometry import project_sector
from tools.ev6.scan_v3 import generate, positions
from tools.ev6.sector_calibration import audit, cycles
from tools.ev6.test_rear_track import cycle


class TestSectorGeometry(unittest.TestCase):
  def test_geometry(self):
    self.assertEqual(project_sector("L", 0, 305), (-9.75, 3.05))
    self.assertEqual(project_sector("R", 19, 305), (-.25, -3.05))
    for slot in range(20, 56):
      x, y = project_sector("L", slot, 465)
      self.assertAlmostEqual(math.hypot(x, y), 4.65)
      self.assertAlmostEqual(math.degrees(math.atan2(x, y)), (slot-19.5)*2.5)
      self.assertEqual((x, -y), project_sector("R", slot, 465))
    for args in [("L", -1, 1), ("R", 56, 1), ("?", 0, 300), ("L", 0, 8000), ("R", 17, 0)]:
      self.assertIsNone(project_sector(*args))

  def test_group_boundary(self):
    data = bytearray(32)
    struct.pack_into("<HBB", data, 24, 320, 4, 2)
    struct.pack_into("<HBB", data, 28, 320, 13, 2)
    self.assertEqual(list(positions(0x28a, data)), [("R", 19, 320, 4, 2, -.25, -3.2)])
    self.assertFalse(list(positions(0x270, data[:-1])))
    self.assertFalse(list(positions(0x241, data)))

  def test_xy_matches_sample_and_preserves_median(self):
    import json
    radar = RadarInterface()
    for i in range(3):
      event = cycle(i, left=1, slot=18)
      frame = event.can[3]  # group 2 frame (sectors 14-20)
      data = bytearray(frame.dat)
      for offset in (20, 24):
        struct.pack_into("<H", data, offset, 250+10*i)
      frame.dat = bytes(data)
      payload = radar.update(event)
    row = json.loads(payload)["rear_tracks"]["L"]
    self.assertEqual((row["slot"], row["raw"], row["sample_raw"]), (18, 260, 270))
    self.assertEqual((row["scan_x_est_m"], row["scan_y_est_m"]), (-.75, 2.7))

  def test_cycles(self):
    frames = [(0, 0, 160, bytes(8)+struct.pack("<4H", *([1152]*4))+bytes(8))]
    frames += [(i*1000000, 1, 624+i, bytes(32)) for i in range(8)]
    rows = list(cycles(frames, "L"))
    self.assertEqual((len(rows), rows[0][1], len(rows[0][2])), (1, 10, 56))
    self.assertFalse(list(cycles(frames[1:], "L")))
    self.assertFalse(list(cycles(frames, "R")))
    self.assertFalse(list(cycles(frames[:-1], "L")))
    self.assertFalse(list(audit(rows)))
    with self.assertRaises(ValueError):
      list(cycles(frames[::-1], "L"))

  def test_mode_and_shift(self):
    # 10 m/s at 20 Hz. A fixed lateral profile advances by one bin per cycle.
    rows = []
    for n in range(45):
      strip = [(300+10*((j+n) % 29), 4, 1) for j in range(20)]
      fan = [(4000-50*n, 4, 1)]*36
      rows.append((50_000_000*n, 10, strip+fan))
    result = list(audit(rows))
    self.assertEqual([r[3] for r in result if r[0] == "strip"], [1, 2, 3, 4])
    self.assertAlmostEqual(result[-5][3], 1, delta=.005)

  def test_generated_dbc_is_current(self):
    path = Path(__file__).resolve().parents[2] / "openpilot/system/manager/ev6_research/ev6_scan_v3.dbc"
    self.assertEqual(path.read_text(), generate())

  def test_dbc(self):
    try:
      import cantools
    except ImportError:
      self.skipTest("cantools required for offline DBC cross-check")
    db = cantools.database.load_string(generate(), database_format="dbc", strict=True)
    self.assertEqual(len(db.messages), 18)
    for addr in (626, 650):
      msg = db.get_message_by_frame_id(addr)
      self.assertEqual(msg.get_signal_by_name("Y_MAG_EST_19").start, 192)
      self.assertEqual(msg.get_signal_by_name("RANGE_EST_20").start, 224)
