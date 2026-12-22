import unittest

from tools.ev6.rear_audit import MS, audit, counts


class TestRearAudit(unittest.TestCase):
  def test_fields(self):
    for side, offsets in (("L", (160, 139, 152)), ("R", (184, 163, 172))):
      for i, shift in enumerate(offsets):
        frames = [(0, 1 << shift), (2250*MS, 0), (2250*MS+1, 1 << shift)]
        expected = [2, 0, 0, 0]
        expected[i+1] = 1
        self.assertEqual(counts(frames, 2000*MS, side), expected)
        self.assertEqual(counts(frames, 2000*MS, "R" if side == "L" else "L"), [2, 0, 0, 0])

  def test_missing(self):
    self.assertEqual(counts([], 0, "L"), [0, None, None, None])

  def test_unordered(self):
    with self.assertRaises(ValueError):
      list(audit([(t, 2, 490, bytes(32)) for t in (10, 1)]))
