"""Which road of the map the car is on, as a small sideways correction for the position filter. Display only.

The receiver is a few metres beside the truth between buildings, and slowly so. A road that runs our way beside that place tells by how much. What it says
goes into the filter instead of moving the picture, so that it is kept through the next turn, where sideways becomes along the road.
"""
import math

import numpy as np

DEGREE = 111319.49
ALONG = .93      # of the length of a piece of road, it runs our way
ROOM = 1.33      # m from the edge of the road to the middle of our car
FARTHEST = 14.   # m beside the road
OTHER = 5.       # m that another road has to be farther away than the one that is believed
SLOWEST = 2.     # m/s
EVERY = .5       # s


def beside(lines, north, east, heading):
  """m to the right that put the car on the road it drives on, 0 when it is on one, None when nothing or more than one road fits.
  lines: rows of north, east, north, east, half width in m, and 1 or -1 where one may only drive along or against the piece."""
  if not len(lines):
    return None
  s, c = math.sin(heading), math.cos(heading)
  ends = np.asarray(lines[:, :4], dtype=float).reshape(-1, 2, 2) - (north, east)
  x, y = ends[..., 0] * c + ends[..., 1] * s, ends[..., 1] * c - ends[..., 0] * s
  along = x[:, 1] - x[:, 0]
  use = ((x[:, 0] <= 0) != (x[:, 1] <= 0)) & (np.abs(along) >= ALONG * np.hypot(along, y[:, 1] - y[:, 0]))
  if lines.shape[1] > 5:
    use &= lines[:, 5] * along >= 0
  if not use.any():
    return None
  x, y, along, room = x[use], y[use], along[use], np.maximum(lines[use, 4].astype(float) - ROOM, 0.)
  middle = y[:, 0] - (y[:, 1] - y[:, 0]) * x[:, 0] / along
  # On a road for both directions ours is the right half, so its middle is on our left
  both = lines[use, 5] == 0 if lines.shape[1] > 5 else np.zeros(len(middle), bool)
  high = np.where(both, 0., room)
  move = middle - np.clip(middle, -room, high)
  best = int(np.argmin(np.abs(move)))
  value = float(move[best])
  if value == 0.:
    return 0.
  if abs(value) > FARTHEST or np.any((np.abs(middle - middle[best]) > 2.) & (np.abs(move) < abs(value) + OTHER)):
    return None
  return value


class RoadMatch:
  def __init__(self, maps):
    self.maps, self.surroundings, self.world, self.next = maps, None, None, 0.

  def update(self, now, lat, lon, heading, speed):
    """As beside(), None most of the time: once in a while is enough."""
    if speed < SLOWEST or 0 <= self.next - now <= EVERY:
      return None
    self.next = now + EVERY
    if self.surroundings is None:
      from openpilot.selfdrive.navigation.scene_world import Surroundings
      self.surroundings = Surroundings(self.maps)
    self.world = self.surroundings.update(lat, lon, now) or self.world
    if self.world is None:
      return None
    north, east = (lat - self.world.lat) * DEGREE, (lon - self.world.lon) * DEGREE * math.cos(math.radians(lat))
    return beside(self.world.lines, north, east, heading) if math.hypot(north, east) < 400 else None
