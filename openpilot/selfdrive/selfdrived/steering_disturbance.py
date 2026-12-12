from collections import deque
from math import isfinite


class SteeringDisturbanceMonitor:
  """EV6 torque sensor units. Report a short wheel displacement under a steady target."""
  def __init__(self):
    self.samples = deque(maxlen=32)
    self.next_alert = 0.

  def update(self, now, cs, active, curvature):
    values = (now, cs.vEgo, cs.steeringAngleDeg, cs.steeringTorque, curvature)
    if (not active or not cs.canValid or cs.canTimeout or cs.steeringPressed or cs.leftBlinker or cs.rightBlinker
        or cs.vEgo < 20. or not all(map(isfinite, values))):
      self.samples.clear()
      return False
    if self.samples:
      delta = now - self.samples[-1][0]
      if delta == 0:
        return False
      if delta < 0 or delta > .05:
        self.samples.clear()
    while self.samples and now - self.samples[0][0] > .15:
      self.samples.popleft()
    self.samples.append((now, cs.steeringAngleDeg, cs.steeringTorque, curvature))
    if now < self.next_alert or now - self.samples[0][0] < .08 or abs(cs.steeringAngleDeg - self.samples[0][1]) < 3.:
      return False
    torque = [s[2] for s in self.samples]
    targets = [s[3] for s in self.samples]
    if max(torque) - min(torque) < 150 or (max(targets) - min(targets)) * cs.vEgo ** 2 > .25:
      return False
    self.next_alert = now + 3.
    return True
