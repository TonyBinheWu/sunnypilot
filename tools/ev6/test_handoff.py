import unittest

from openpilot.system.manager.ev6_research.handoff import Handoff, MS


class TestHandoff(unittest.TestCase):
  def sequence(self, n=5, gap=100, left=False, echo=True):
    h = Handoff()
    for i in range(n):
      t = i * 50 * MS
      h.observe(t, 0, 0x1ba, bytes([0, 0, 0, 64 if left else 0, 0 if left else 1]) + bytes(19))
      h.sector(t, "R", [(300, 4, 1)] + [(8000, 13, 1)] * 6)
    for i in range(3):
      t = ((n-1)*50 + gap + i*30) * MS
      bits = (35 << 24) | (7 << 44) | (i*4 << 64) | (1978 << 78) | (2120 << 91)
      h.observe(t, 1, 0x180, bits.to_bytes(32, "little"))
    h.observe(t+30*MS, 128 if echo else 0, 0x1ea, ((1 << 96) | (6 << 75)).to_bytes(32, "little"))
    self.assertEqual(h.recent(t+2000*MS), [])
    return h.recent(t+50*MS)[0]

  def test_sequence(self):
    e = self.sequence()
    self.assertEqual((e["side"], e["prior_ms"], e["echo_ms"]), ("R", 160, 30))

  def test_missing_evidence(self):
    self.assertIsNone(self.sequence(n=4)["prior_ms"])
    self.assertIsNone(self.sequence(left=True)["prior_ms"])
    self.assertIsNone(self.sequence(gap=2100)["prior_ms"])
    self.assertIsNone(self.sequence(echo=False)["echo_ms"])

  def test_invalid_and_jumping(self):
    for raw in (8000, 610):
      h = Handoff()
      for i in range(10):
        t = 50 * i * MS
        h.bcw["L"] = t
        h.sector(t, "L", [(raw if i % 2 else 300, 4, 1)])
      self.assertFalse(h.last_run)

  def test_sweep_requires_complete_cycles(self):
    h = Handoff()
    for i in range(6):
      for g in range(7):
        scan = [(8000, 13, 1)] * 7
        slot = 20 + i*3
        if g == slot // 7:
          scan[slot % 7] = (200+i*20, 4, 1)
        h.record_scan(i*50*MS, "R", g, scan)
    self.assertTrue(h.sweep("R", 0, 250*MS)[1])
    self.assertFalse(h.sweep("L", 0, 250*MS)[1])
    self.assertFalse(h.sweep("R", 0, 400*MS)[1])
    del h.history["R"][2]
    self.assertFalse(h.sweep("R", 0, 250*MS)[1])

  def test_simultaneous_low_seven_bits(self):
    h = Handoff()
    for i, x in enumerate((69, 70, 72)):
      for key, pos in ((242, x), (114, 1131)):
        bits = (35 << 24) | (key << 44) | (pos << 64) | (1976 << 78) | (2030 << 91)
        h.observe(i*30*MS, 1, 0x180, bits.to_bytes(32, "little"))
    self.assertEqual([(e["object_id"], e["id8"]) for e in h.events], [(114, 242)])

  def test_adjacent_pairs(self):
    for flag, gap, bcw in ((2, 0, True), (1, 0, True), (2, 100, True), (2, 0, False)):
      h = Handoff()
      if bcw:
        h.observe(0, 0, 0x1ba, bytes([0, 0, 0, 64]) + bytes(20))
      for i in range(10):
        t = (50*i + (gap if i >= 5 else 0))*MS
        samples = [(8000, 13, 0)]*49
        samples[17] = (110, 4, 1)
        j = 20 + 2*i
        samples[j:j+2] = [(250, 4, flag), (270, 4, 2)]
        for k in range(7):
          h.record_scan(t, "L", k, samples[7*k:7*k+7])
      self.assertEqual(h.history["L"][-1][1], 17)
      if gap or flag != 2:
        self.assertFalse(h.pending)
        continue
      hit = h.pending["L"]
      self.assertEqual(hit[2][0], (20, 250))
      self.assertEqual(hit[1], bcw)
      self.assertFalse(h.link_pair(dict(t=t+251*MS), hit))
      for delta in (-50, 50):
        e = dict(t=t-delta*MS)
        self.assertTrue(h.link_pair(e, hit))
        self.assertEqual(e["pair_ms"], delta)

  def test_raw_echo_counts(self):
    h = Handoff()
    data = ((1 << 160) | (2 << 184)).to_bytes(32, "little")
    for bus in (0, 2, 192, 128):
      h.observe(0, bus, 0x1ea, data)
    h.observe(MS, 128, 0x1ea, bytes(32))
    self.assertEqual(h.echo_counts, dict(total=2, lf72=0, rf96=0, lr160=1, rr184=1))
    self.assertFalse(h.events)
