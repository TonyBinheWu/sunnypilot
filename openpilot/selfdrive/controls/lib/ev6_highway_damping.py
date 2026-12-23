"""Damps the one second wobble of the EV6 above 90 km/h.

Measured at 115 km/h: the model's target swings 0.47 degrees at 0.9 Hz while the steering follows with half of that, half
a period late, so the model keeps correcting a correction that is still on its way. Softening small quick swings of the
target breaks the circle. The change to the target is bounded, so curves and larger corrections still get through.
"""
import math
import os

OFF_SWITCH = "/data/ev6_no_highway_damping"
START, FULL, KEEP = 25.0, 28.0, 0.45     # m/s, m/s, share of small quick swings kept from FULL on
CORNER_HZ = 0.25
MAX_SWING = 0.25                          # m/s^2, swings beyond this pass unchanged


def enabled():
  return not os.path.exists(OFF_SWITCH)


class HighwayDamping:
  def __init__(self, dt=0.01):
    self.alpha = 1 - math.exp(-2 * math.pi * CORNER_HZ * dt)
    self.slow = None

  def update(self, curvature, speed, active):
    if not active or self.slow is None:
      self.slow = curvature
      return curvature
    self.slow += (curvature - self.slow) * self.alpha
    if speed <= START:
      return curvature
    keep = 1.0 - (1.0 - KEEP) * min(1.0, (speed - START) / (FULL - START))
    limit = MAX_SWING / speed ** 2
    return curvature - (1.0 - keep) * min(max(curvature - self.slow, -limit), limit)
