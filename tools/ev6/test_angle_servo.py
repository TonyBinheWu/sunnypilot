"""Offline tests for the EV6 steering angle servo."""
import importlib.util
import math
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

spec = importlib.util.spec_from_file_location("ev6_angle_servo", Path(__file__).resolve().parents[2] / "openpilot/selfdrive/controls/lib/ev6_angle_servo.py")
servo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(servo)


def simulate(target, speed, seconds=12, delay=10, stiffness=1.0, viscous=2.0, friction=1.0, push=0.0):
  """The identified EPS with other parameters than the servo assumes. Returns target and angle, both as seen `lag` later."""
  s, angle, rate, torques, angles = servo.AngleServo(), 0.0, 0.0, [0.0] * delay, []
  k, c, f = (np.interp(speed, servo.SPEEDS, table) * scale for table, scale in
             ((servo.STIFFNESS, stiffness), (servo.VISCOUS, viscous), (servo.FRICTION, friction)))
  for i in range(int(seconds * 100)):
    s.feed(target(i / 100))
    torque, _ = s.update(round(angle, 1), speed, 0.0, 31, False)
    step = 10 / 384 if speed < 11 else 2 / 330
    torques.append(float(np.clip(torque, torques[-1] - step, torques[-1] + step)))
    for _ in range(4):
      drag = f * math.tanh(rate / 1.5) / rate if abs(rate) > 1e-6 else f / 1.5
      rate = (rate + 0.0025 * (torques[-1 - delay] - k * angle + push) / 0.0006) / (1 + 0.0025 * (c + drag) / 0.0006)
      angle += 0.0025 * rate
    angles.append(angle)
  return np.array(angles), np.array(torques[delay:])


class TestAngleServo(unittest.TestCase):
  def test_setting(self):
    class Params:
      def __init__(self, value):
        self.value = value

      def get(self, key):
        if self.value is KeyError:
          raise KeyError(key)
        return self.value

    for value, mode in ((0, 0), (1, 1), (2, 2), (3, 0), (-1, 0)):
      self.assertEqual(servo.read_mode(Params(value)), mode)
    self.assertEqual(servo.blend_speeds(servo.TO_85), servo.BLEND_SPEEDS_85)
    self.assertEqual(servo.blend_speeds(servo.TO_125), servo.BLEND_SPEEDS)

    with tempfile.TemporaryDirectory() as folder:
      on, only_85 = Path(folder) / "on", Path(folder) / "85"
      with mock.patch.object(servo, "SWITCH", str(on)), mock.patch.object(servo, "ONLY_TO_85", str(only_85)):
        only_85.touch()
        self.assertEqual(servo.mode_from_files(), servo.OFF)
        on.touch()
        for missing in (None, KeyError):  # not set yet, or a params library that does not know it
          self.assertEqual(servo.read_mode(Params(missing)), servo.TO_85)
        only_85.unlink()
        self.assertEqual(servo.read_mode(Params(None)), servo.TO_125)
        self.assertEqual(servo.read_mode(Params(0)), servo.OFF)  # sunnylink wins over the files

  def test_settles_on_target_with_wrong_model(self):
    for speed in (4, 5, 8, 13, 17, 19, 21, 23.5, 26, 30, 34):
      for plant in ({}, {"delay": 16, "viscous": 1.3, "friction": 0.6}, {"delay": 5, "stiffness": 1.4, "viscous": 3}, {"stiffness": 0.7, "push": 0.03}):
        angles, _ = simulate(lambda t: 10 * min(1, max(0, t - 1)), speed, 20, **plant)
        with self.subTest(speed=speed, plant=plant):
          self.assertLess(abs(angles[-200:] - 10).max(), 1.5)
          self.assertLess(angles.max(), 13)
          self.assertLess(np.ptp(angles[-600:]), 0.5)  # no hunting

  def test_symmetric_and_bounded(self):
    left, torque = simulate(lambda t: 200.0 * (t > 1), 13, 4)
    right, _ = simulate(lambda t: -200.0 * (t > 1), 13, 4)
    np.testing.assert_allclose(left, -right, atol=1e-6)
    self.assertLessEqual(abs(torque).max(), 1.0)
    self.assertGreater(left[-1], 0)

  def test_creeping(self):
    # the integral rests below 4 m/s in the car, so only the bounds are checked here
    for speed in (0.4, 1.5, 3.0):
      angles, torque = simulate(lambda t: 30 * min(1, max(0, t - 1)), speed, 15, delay=16)
      self.assertLess(np.ptp(angles[-400:]), 0.5)
      self.assertLess(abs(torque).max(), 0.6)
    _, torque = simulate(lambda t: 400.0 * (int(t) % 2), 0.5, 6)
    self.assertLessEqual(abs(torque).max(), 1.0)

  def test_rests_at_zero(self):
    angles, torque = simulate(lambda t: 0.0, 15, 10)
    self.assertEqual((abs(angles).max(), abs(torque).max()), (0, 0))

  def test_integral(self):
    s = servo.AngleServo()
    for _ in range(20000):
      s.feed(3.0)
      s.update(0.0, 15, 0.0, 31, True)
    self.assertEqual(s.integral, 0)
    for _ in range(20000):
      s.update(0.0, 15, 0.0, 31, False)
    self.assertLessEqual(s.integral, servo.INTEGRAL_LIMIT)
    s.reset()
    self.assertEqual(s.integral, 0)

  def test_any_delay(self):
    s = servo.AngleServo()
    for delay in (0, 1, 5, 31, 100, 10000):
      s.feed(1.0)
      self.assertTrue(math.isfinite(s.update(0.0, 10, 0.0, delay, False)[0]))

  def test_original_controller_outside_the_data(self):
    self.assertEqual([servo.weight(v) for v in (0, 1, 15, 23.5, 25, 34, 36.2, 40)], [1, 1, 1, 1, 1, 1, 0, 0])
    self.assertEqual([servo.weight(v, servo.BLEND_SPEEDS_85) for v in (0, 1, 15, 23.5, 25, 33)], [1, 1, 1, 1, 0, 0])

  def test_tables_belong_together(self):
    for table in (servo.STIFFNESS, servo.VISCOUS, servo.FRICTION):
      self.assertEqual(len(table), len(servo.SPEEDS))
    self.assertEqual(len(servo.GAIN), len(servo.GAIN_SPEEDS))

  def test_highway_curve_and_straight(self):
    # 1.5 degrees is a sharp highway curve
    for speed in (26, 30, 34):
      for plant in ({}, {"stiffness": 0.6}, {"stiffness": 1.3, "friction": 1.4}, {"delay": 14}):
        angles, torque = simulate(lambda t: 1.5 * min(1, max(0, (t - 1) / 2)), speed, 20, **plant)
        with self.subTest(speed=speed, plant=plant):
          self.assertLess(abs(angles[-200:] - 1.5).max(), 0.4)
          self.assertLess(angles.max(), 2.0)
          self.assertLess(np.ptp(angles[-600:]), 0.25)
          self.assertLess(abs(torque).max(), 0.3)


if __name__ == "__main__":
  unittest.main()
