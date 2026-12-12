import unittest
from types import SimpleNamespace

from openpilot.selfdrive.selfdrived.steering_disturbance import SteeringDisturbanceMonitor


class TestSteeringDisturbance(unittest.TestCase):
  def trace(self, monitor, start=0., *, active=True, angle=True, impulse=True, changing_target=False, **kwargs):
    cs = SimpleNamespace(**(dict(vEgo=24., steeringPressed=False, canValid=True, canTimeout=False,
                                 leftBlinker=False, rightBlinker=False) | kwargs))
    hits = []
    for i in range(28):
      cs.steeringAngleDeg = min(4., max(0., (i-10)*.5)) if angle else 0.
      cs.steeringTorque = -200. if impulse and 10 <= i <= 16 else 10.
      hits.append(monitor.update(start + i*.01, cs, active, i*.00015 if changing_target else .0008))
    return sum(hits)

  def test_onset_and_cooldown(self):
    monitor = SteeringDisturbanceMonitor()
    self.assertEqual(self.trace(monitor), 1)
    self.assertEqual(self.trace(monitor, 1.), 0)
    self.assertEqual(self.trace(monitor, 4.), 1)

  def test_ignore_other_maneuvers_and_faults(self):
    for case in [dict(impulse=False), dict(angle=False), dict(changing_target=True), dict(active=False),
                 dict(steeringPressed=True), dict(leftBlinker=True), dict(rightBlinker=True),
                 dict(vEgo=10.), dict(canValid=False), dict(canTimeout=True)]:
      with self.subTest(case=case):
        self.assertEqual(self.trace(SteeringDisturbanceMonitor(), **case), 0)
