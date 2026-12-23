import importlib.util
import math
import unittest
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location("ev6_highway_damping", Path(__file__).resolve().parents[2] / "openpilot/selfdrive/controls/lib/ev6_highway_damping.py")
hd = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hd)


def run(target, speed, seconds=20):
  damping = hd.HighwayDamping()
  wanted = np.array([target(i / 100) for i in range(int(seconds * 100))])
  return wanted, np.array([damping.update(float(w), speed, True) for w in wanted])


class TestHighwayDamping(unittest.TestCase):
  def test_untouched_up_to_90(self):
    for speed in (0.0, 10.0, 25.0):
      wanted, out = run(lambda t: 1e-3 * math.sin(6 * t), speed)
      np.testing.assert_array_equal(wanted, out)

  def test_wobble_is_halved_with_little_lag(self):
    wanted, out = run(lambda t: 1.4e-4 * math.sin(2 * math.pi * 0.9 * t), 32.0)
    turn = np.exp(-2j * math.pi * 0.9 * np.arange(1000) / 100)
    gain = (out[-1000:] @ turn) / (wanted[-1000:] @ turn)
    self.assertAlmostEqual(abs(gain), 0.5, delta=0.03)
    self.assertLess(abs(math.degrees(np.angle(gain))), 20)

  def test_curves_arrive_and_change_is_bounded(self):
    speed = 30.0
    for target in (lambda t: 1.5e-3 * min(1, max(0, t - 2) / 3), lambda t: 3e-3 * (t > 2), lambda t: -3e-3 * (int(t) % 2)):
      wanted, out = run(target, speed)
      self.assertLessEqual(abs(wanted - out).max() * speed ** 2, 0.55 * hd.MAX_SWING + 1e-9)
    wanted, out = run(lambda t: 1.5e-3 * (t > 2), speed)
    self.assertAlmostEqual(out[-1], 1.5e-3, delta=1e-6)

  def test_starts_from_the_current_curve(self):
    damping = hd.HighwayDamping()
    damping.update(0.0, 30, True)
    damping.update(2e-3, 30, False)
    self.assertAlmostEqual(damping.update(2e-3, 30, True), 2e-3)


if __name__ == "__main__":
  unittest.main()
