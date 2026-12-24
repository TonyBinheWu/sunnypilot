"""Tells vehicles from parked cars, guard rails and signs: a vehicle has been seen driving. Display only.

Adapted from andy741217/carrotpilot angle-servo b351173f7.
"""
import math

MOVING = 1.5    # m/s over ground
WAY = 5.0       # m driven in one go before a target counts as a vehicle, parked cars seem to move by up to about 3 m
STANDING = 2.0  # s that a vehicle stands still while we drive (faster than DRIVING) until it counts as parked
DRIVING = 3.0   # m/s
STEER_TO_CURVE = math.radians(1) / (16.0 * 2.9)  # 1/m per degree of steering wheel, EV6 steer ratio and wheelbase


def turn_rate(v_ego, steering_deg):
  """rad/s to the left."""
  return v_ego * steering_deg * STEER_TO_CURVE


def ground_speed(v_lead, y_rel, turn):
  """Speed along our direction. While we turn, everything beside us (y_rel to the left) seems to move by turn * y_rel."""
  return v_lead - turn * y_rel


class Movers:
  def __init__(self, gap=.2, memory=1.):
    self.gap = gap        # s a target may drop out while it drives WAY
    self.memory = memory  # s a target may drop out and still be known as a vehicle
    self.ways = {}   # key -> (m driven without a break, last seen)
    self.known = {}  # key -> (last seen, s standing while we drive)

  def update(self, targets, v_ego, now):
    """targets: (key, speed over ground). Returns the keys of those that are vehicles."""
    self.ways = {key: way for key, way in self.ways.items() if 0 <= now - way[1] < self.gap}
    self.known = {key: known for key, known in self.known.items() if 0 <= now - known[0] < self.memory}
    for key, speed in targets:
      if abs(speed) > MOVING:
        way, before = self.ways.get(key, (0., now))
        way = speed * (now - before) + (way if way * speed > 0 else 0.)
        self.ways[key] = way, now
        if abs(way) >= WAY or key in self.known:
          self.known[key] = now, 0.
      else:
        self.ways.pop(key, None)
        if key in self.known:
          before, standing = self.known[key]
          standing += now - before if v_ego > DRIVING else 0.
          if standing < STANDING:
            self.known[key] = now, standing
          else:
            del self.known[key]
    return {key for key, _ in targets if key in self.known}
