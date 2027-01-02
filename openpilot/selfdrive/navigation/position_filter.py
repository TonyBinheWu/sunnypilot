"""Satellite position, speed of the wheels and turn rate taken together, for display only.

The receiver's errors change slowly and grow between high buildings, the wheels and the gyroscope do not know them. What each fix says about the
scale of the speed and the offset of the gyroscope is kept, so that the way goes on better without reception. Measured on 113 recorded minutes:
after 30 s without a fix 2.9 m beside it instead of 5.3 m (median).
"""
import math

import numpy as np

DEGREE = 111319.49         # m
SLOW = .3                  # m/s, below it the gyroscope only shows its offset
LASTING, LONGEST = 2., 20.  # s that an error of the receiver stays the same: with a good fix, and between buildings
GATE = 16.                 # squared deviations, a fix farther away is a jump
JUMP = 6.                  # s of such fixes after which they are believed
STANDS = .05               # m/s, and m that a fix may be off before a standing car is moved on the map
STAYS = 12.
ROAD, ROAD_LASTING = 2.5, 3.  # m that the map and the edge of a road are sure to, and so many looks that say the same
GAP, LOST = .5, 3.         # s between two calls: a pause, and too long to go on


def turned(angle):
  return math.atan2(math.sin(angle), math.cos(angle))


class PositionFilter:
  """North, east in metres from the first fix, heading, scale of the speed, offset of the turn rate."""
  def __init__(self):
    self.reset()

  def reset(self):
    self.origin = self.state = self.cover = self.at = self.fixed = None
    self.doubt = 0.0

  @property
  def ready(self):
    return self.state is not None

  @property
  def heading(self):
    return float(self.state[2]) % (2 * math.pi)

  @property
  def place(self):
    return self._degrees(self.state[0], self.state[1])

  def _degrees(self, north, east):
    return float(self.origin[0] + north / DEGREE), float(self.origin[1] + east / (DEGREE * math.cos(math.radians(self.origin[0]))))

  def _metres(self, lat, lon):
    return np.array([(lat - self.origin[0]) * DEGREE, (lon - self.origin[1]) * DEGREE * math.cos(math.radians(self.origin[0]))])

  def place_at(self, past, speed):
    """Where the car was `past` seconds ago."""
    way = speed * self.state[3] * past
    return self._degrees(self.state[0] - math.cos(self.state[2]) * way, self.state[1] - math.sin(self.state[2]) * way)

  def move(self, now, speed, yaw_rate):
    """speed: m/s, negative backwards."""
    dt, self.at = 0.0 if self.at is None else now - self.at, now
    if self.state is None or dt == 0.0:
      return
    if not 0 < dt < LOST or not (math.isfinite(speed) and math.isfinite(yaw_rate)):
      self.reset()
      return
    north, east, heading, scale, offset = self.state
    turn = (yaw_rate - offset if abs(speed) > SLOW else 0.0) * dt
    middle, way = heading + turn / 2, speed * scale * dt
    s, c = math.sin(middle), math.cos(middle)
    self.state = np.array([north + c * way, east + s * way, heading + turn, scale, offset])
    f = np.eye(5)
    f[0, 2], f[1, 2], f[0, 3], f[1, 3], f[2, 4] = -s * way, c * way, c * speed * dt, s * speed * dt, -dt
    slack = (1. if dt < GAP else 10.) * dt
    self.cover = f @ self.cover @ f.T + np.diag([5e-4 * (speed * dt) ** 2 + 1e-5 * slack] * 2 + [1.6e-5 * slack + 4e-4 * turn ** 2, 1e-7 * slack, 1e-9 * slack])

  def _learn(self, h, error, noise):
    gain = self.cover @ h.T @ np.linalg.inv(h @ self.cover @ h.T + noise)
    self.state = self.state + gain @ error
    self.cover = (np.eye(5) - gain @ h) @ self.cover
    self.state[3], self.state[4] = np.clip(self.state[3], .9, 1.1), np.clip(self.state[4], -.01, .01)

  def see_road(self, aside):
    """The road is so many m to the right of us, see road_match.py."""
    if self.state is None or not aside:
      return
    heading = self.state[2]
    self._learn(np.array([[-math.sin(heading), math.cos(heading), 0., 0., 0.]]), np.array([aside]), np.array([[ROAD ** 2 * ROAD_LASTING]]))

  def see(self, now, position, accuracy, course, speed, fixed):
    """A new fix. position: latitude, longitude at the time `fixed`, course in rad or None. Call move() first."""
    if not (math.isfinite(accuracy) and accuracy > 0):
      return
    accuracy, every = max(accuracy, 1.), LASTING if self.fixed is None else min(max(fixed - self.fixed, .05), LASTING)
    self.fixed = fixed
    if self.state is None:
      if course is None:
        return
      self.origin = position
      self.state = np.array([0., 0., course, 1., 0.])
      self.cover = np.diag([accuracy ** 2, accuracy ** 2, .01, 9e-4, 4e-6])
    old = min(max(now - fixed, 0.), 1.) * speed
    ahead = self._metres(*position) + np.array([math.cos(self.state[2]), math.sin(self.state[2])]) * old
    error, h = ahead - self.state[:2], np.eye(2, 5)
    if abs(speed) < STANDS and math.hypot(*error) < max(STAYS, 2 * accuracy):
      self.doubt = 0.0
      return  # the car stands, only the error of the receiver moves
    if error @ np.linalg.inv(self.cover[:2, :2] + np.eye(2) * accuracy ** 2) @ error > GATE:
      self.doubt += every
      if self.doubt < JUMP:
        return
      self.cover[0, 0] += float(error @ error)
      self.cover[1, 1] += float(error @ error)
    self.doubt = 0.0
    lasting = min(max(1.5 * accuracy, LASTING), LONGEST) / every  # so many fixes say the same
    self._learn(h, error, np.eye(2) * accuracy ** 2 * lasting)
    if course is not None:
      h = np.zeros((1, 5))
      h[0, 2] = 1
      self._learn(h, np.array([turned(course - self.state[2])]), np.array([[math.radians(2.) ** 2 * lasting]]))
