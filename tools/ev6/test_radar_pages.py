import unittest
from types import SimpleNamespace as Obj

from tools.ev6 import radar_pages as pages


class TestRadarPages(unittest.TestCase):
  def test_reverse_hold_and_restore(self):
    p = pages.RadarPages()
    self.assertEqual(p.update("drive", 12, 0), 0)
    p.move(1)
    self.assertEqual(p.update("reverse", -1, 10), 1)
    p.move(1)
    self.assertEqual(p.update("drive", 1, 15), 1)
    self.assertEqual(p.update("drive", 1, 19.9), 1)
    self.assertEqual(p.update("drive", 1, 20), 0)

  def test_cancel(self):
    for gear, speed in (("park", 0), ("drive", 3), ("", 0), ("reverse", -3), ("drive", float("nan"))):
      p = pages.RadarPages()
      self.assertEqual(p.update("reverse", 0, 1), 1)
      self.assertEqual(p.update(gear, speed, 2), 0)
      self.assertEqual(p.update("drive", 0, 3), 0)

  def test_manual_zoom_only_at_low_speed(self):
    p = pages.RadarPages()
    p.update("drive", 0, 1)
    p.move(1)
    self.assertEqual(p.update("drive", 0, 1), 1)
    p.move(1)
    self.assertEqual(p.update("drive", 0, 1), 0)
    p.move(-1)
    self.assertEqual(p.update("drive", 0, 2), 1)
    self.assertEqual(p.update("drive", 12, 3), 0)
    p.move(1)
    self.assertEqual(p.update("drive", 12, 4), 0)

  def test_all_sources(self):
    pts = [Obj(trackId=i, radarSource=name, dRel=i, yRel=2) for name in ("frontRadar", "corner180", "corner235") for i in range(20)]
    pts[-1].yRel = float("nan")
    self.assertEqual(len(pages.radar_rows(Obj(points=pts[:30], displayPoints=pts[10:]))), 59)

  def test_lead(self):
    lead = Obj(present=True, radar=True, modelProb=0.9, dRel=21, yRel=0)
    self.assertEqual(pages.lead_source(lead), "FUSION")
    lead.radar = False
    self.assertEqual(pages.lead_source(lead), "VISION")
    lead.modelProb = 0.1
    self.assertIsNone(pages.lead_source(lead))
    lead.radar = True
    self.assertEqual(pages.lead_source(lead), "RADAR")

  def test_arcs(self):
    self.assertEqual(pages.arc_points(0, 15, 2.9, 1.9)[0][-1], (-5, -0.95))
    self.assertGreater(pages.arc_points(240, 15, 2.9, 1.9)[1][-1][1], 0.95)
    self.assertFalse(pages.arc_points(0, 0, 2.9, 1.9))


class TestSpasMonitor(unittest.TestCase):
  def test_rx_length_echo_and_expiration(self):
    monitor = pages.SpasMonitor()
    def observe(address, size, src=0, valid=True):
      frame = Obj(address=address, dat=bytes(size), src=src)
      monitor.observe(Obj(valid=valid, logMonoTime=100, can=[frame]))

    observe(0x165, 24, src=128)
    observe(0x165, 24, valid=False)
    observe(0x16A, 24)
    self.assertNotIn("RX", monitor.label(100))
    observe(0x165, 24)
    self.assertEqual(monitor.label(100).count("RX"), 1)
    observe(0x16A, 32, src=2)
    self.assertEqual(monitor.label(101).count("RX"), 2)
    self.assertNotIn("RX", monitor.label(1_000_000_100))

  def test_model_to_radar(self):
    curve = Obj(x=[0, 4, 84], y=[0, 2, 2])
    model = Obj(position=curve, laneLines=[curve, curve], laneLineProbs=[0.8, 0.1])
    segments = list(pages.road_segments(model, 2))
    self.assertEqual([s[0] for s in segments], [True, True, False, False])
    self.assertEqual(segments[0][1:], ((0, -1), (2, -2)))
    self.assertEqual(segments[1][2], (80, -2))

  def test_model_gaps_and_bounds(self):
    curve = Obj(x=[1, 2, 3, 4, 5], y=[0, float("nan"), 0, -12, -12])
    model = Obj(position=curve, laneLines=[], laneLineProbs=[])
    segments = list(pages.road_segments(model, 0))
    self.assertEqual(len(segments), 1)
    self.assertAlmostEqual(segments[0][2][1], 8.4)

  def test_rear_research_rx_only(self):
    monitor = pages.SpasMonitor()

    def rx(addr, src=1, length=32, valid=True):
      frame = Obj(address=addr, src=src, dat=bytes(length))
      monitor.observe(Obj(valid=valid, logMonoTime=100, can=[frame]))

    rx(0x241, length=24)
    rx(0x279, length=24)
    rx(0x1b6, src=0)
    rx(0x1fb, length=24)
    rx(0x2bb, valid=False)
    self.assertEqual(monitor.samples(101)[:4], (0, 0, 0, ""))
    for addr in [0x1b6, 0x1b6, 0x1b9, 0x1fb, 0x2be]:
      rx(addr)
    self.assertEqual(monitor.samples(101)[:4], (2, 1, 1, ""))
    self.assertEqual(monitor.samples(99)[:4], (0, 0, 0, ""))
    self.assertEqual(monitor.samples(250000100)[:4], (0, 0, 0, ""))

  def test_side_speed_excludes_front_and_unverified_rear(self):
    def point(y, v, x=0, source="corner180"):
      return Obj(yRel=y, dRel=x, vRel=v, radarSource=source)
    tracks = [point(2, 2, -1), point(2, 3, .3), point(2, 1, source="frontRadar"), point(-3, float("nan"))]
    self.assertEqual(pages.side_speed(tracks, 1), "--")
    self.assertEqual(pages.side_speed(tracks, -1), "--")
    tracks.extend([point(3, 4), point(-3.7, -10.8, .2), point(4, 8)])
    self.assertEqual(pages.side_speed(tracks, 1), "+4.0")
    self.assertEqual(pages.side_speed(tracks, -1), "-10.8")

  def test_entry_marker_and_expiry(self):
    monitor = pages.SpasMonitor()
    for i in range(3):
      bits = (35 << 24) | (7 << 44) | (i*4 << 64) | (1978 << 78) | (2120 << 91)
      frame = Obj(address=0x180, src=1, dat=bits.to_bytes(32, 'little'))
      monitor.observe(Obj(valid=True, logMonoTime=i*30_000_000, can=[frame]))
    self.assertEqual(monitor.samples(60_000_000)[3], "R")
    self.assertEqual(monitor.samples(2_060_000_000)[3], "")

  def test_combined_scan(self):
    import json
    from openpilot.system.manager.ev6_research.radar_interface import RadarInterface
    monitor = pages.SpasMonitor()
    data = bytearray(32)
    data[8:12] = bytes.fromhex("68000301")
    data[12:16] = bytes.fromhex("401f0d01")
    data[28:32] = bytes.fromhex("57000602")
    event = Obj(valid=True, logMonoTime=100, can=[Obj(address=0x28d, src=1, dat=data)])
    payload = RadarInterface().update(event)
    row = json.loads(payload)["rows"][0]
    self.assertEqual(row["scan_v2"][1], [104, 3, 1])
    monitor.observe_xy(payload)
    self.assertEqual(monitor.samples(101)[4:6], (None, .87))
    self.assertEqual(monitor.test_points(101)[1], ((10.4, 4.8),))
    self.assertEqual(monitor.ranges(250000100), (None, None))
    del row["scan_v2"]
    monitor.observe_xy(json.dumps(dict(schema="EV6_XY_V1", rows=[row])))
    self.assertEqual(monitor.ranges(101), (None, None))
    self.assertEqual(monitor.test_points(101)[1], ((10.4, 4.8),))

  def test_xy_experiment(self):
    import json
    from openpilot.system.manager.ev6_research.radar_interface import RadarInterface
    radar = RadarInterface()
    monitor = pages.SpasMonitor()
    def frame(a, raw, bus=1):
      return Obj(address=a, src=bus, dat=(raw << 64).to_bytes(32, "little"))
    packet = Obj(valid=True, logMonoTime=100, can=[frame(0x270, 135 | (4095 << 11)), frame(0x28f, 600 | (70 << 11)),
                                                 frame(0x270, 0, 0), frame(0x277, 1856)])
    monitor.observe(packet)
    self.assertEqual(monitor.samples(101)[6:], ((), ()))
    monitor.observe_xy(radar.update(packet))
    self.assertEqual(monitor.test_points(101), (((13.5, -0.05),), ((60, 3.5),)))
    self.assertEqual(monitor.samples(250000100)[6:], ((), ()))
    packet.logMonoTime += 50_000_000
    packet.can = [frame(0x270, 130)]
    self.assertEqual(json.loads(radar.update(packet))["rows"][0]["dxdt"], -10)
    monitor.observe_xy(b"unrelated")
    self.assertEqual(monitor.test_points(packet.logMonoTime), ((), ()))

  def test_bev_edges(self):
    for h in range(215, 721):
      for w in (185, 196, 321):
        view = pages.BevMap(w, h)
        self.assertGreater(view.sx, 0)
        left, front = view.xy(95, 25)
        right, rear = view.xy(-60, -25)
        self.assertTrue(8 < left < view.cx < right < w - 8)
        self.assertTrue(24 <= front < view.cy < rear <= h - 16)
        self.assertGreater(view.xy(-10.4, -4.8)[1], view.cy)

  def test_bev_lines(self):
    curve = Obj(x=[0, 100], y=[1, 1])
    model = Obj(roadEdges=[curve], laneLines=[curve, curve], laneLineProbs=[0.2, 0.9])
    rows = list(pages.road_segments(model, 0, limit=95, bev=True))
    self.assertEqual([edge for edge, _, _ in rows], [True, False])
    self.assertEqual(rows[0][-1], (95, -1))

  def test_passing_side(self):
    for side, y in (("L", 3), ("R", -3)):
      p = Obj(radarSource="corner180", measured=True, trackId=1001, dRel=2, yRel=y, vRel=3)
      self.assertEqual(pages.passing_side([p], side), side)
      self.assertIsNone(pages.passing_side([p], ""))
      p.vRel = -1
      self.assertIsNone(pages.passing_side([p], side))
      p.vRel, p.measured = 3, False
      self.assertIsNone(pages.passing_side([p], side))

  def test_same_side_bcw_style(self):
    m = pages.SpasMonitor()
    import json
    for t in (100, 50_000_100, 100_000_100):
      rows = [dict(id=a, t=t, x=x, y=y, shown=True) for a, x, y in ((0x270, 12, 4), (0x28d, 10.4, 4.8))]
      m.observe_xy(json.dumps(dict(schema="EV6_XY_V1", rows=rows)))
    dots = (((12, 4, False),), ((10.4, 4.8, False),))
    def bcw(l, r, bus=0, t=100_000_100):
      frame = Obj(address=0x1ba, src=bus, dat=bytes([0, 0, 0, l << 6, r]) + bytes(19))
      m.observe(Obj(valid=True, logMonoTime=t, can=[frame]))
    bcw(1, 1, 1)
    self.assertEqual(m.samples(100_000_101)[6:], dots)
    for l, r in ((1, 0), (0, 1), (0, 0), (1, 1)):
      bcw(l, r)
      self.assertEqual(m.samples(100_000_101)[6:], (((12, 4, bool(l)),), ((10.4, 4.8, bool(r)),)))
    self.assertEqual(m.samples(250000100)[6:], dots)
    bcw(1, 1, t=350000100)
    self.assertEqual(m.samples(350000100)[6:], ((), ()))
    m.observe_xy(b"")
    self.assertEqual(m.samples(350000101)[6:], ((), ()))

  def test_rear_stability(self):
    s = pages.RearSelector()
    def frame(i, x, other):
      t = i * 50_000_000
      s.update({624: (t, (x, 3)), 625: (t, (other, 3))}, 624)
      return s.markers(t, False)
    self.assertEqual(frame(0, 10, 11), ())
    self.assertEqual(frame(0, 10, 11), ())
    self.assertEqual(frame(1, 10, 10), ())
    self.assertEqual(frame(2, 10, 9), ((10, 3, False),))
    self.assertEqual(frame(3, 10, 8), ((10, 3, False),))
    self.assertEqual(frame(4, 10, 7), ((8, 3, False),))
    self.assertEqual(frame(5, 35, 50), ())
    self.assertEqual(frame(6, 35, 50), ())
    self.assertEqual(frame(7, 35, 50), ((35, 3, False),))
    self.assertEqual(s.markers(600_000_000, True), ())

  def test_sector_only_requires_same_side_bcw(self):
    m = pages.SpasMonitor()
    m.observe_xy(b'{"schema":"EV6_XY_V1","rows":[]}')  # Legacy snapshots only.
    for i in range(3):
      raw = bytearray(32)
      raw[8+4*i:10+4*i] = (250+i*20).to_bytes(2, "little")
      m.observe(Obj(valid=True, logMonoTime=i*50_000_000, can=[Obj(address=0x28a, src=1, dat=raw)]))
    m.bcw = (100_000_000, True, False)
    self.assertEqual(m.rear_markers(100_000_000), ((), ()))
    m.bcw = (100_000_000, False, True)
    self.assertEqual(m.rear_markers(100_000_000), ((), ((None, None, True),)))
    self.assertEqual(m.rear_markers(250_000_000), ((), ()))
