"""In P the view swings around our own car and the road fades away, in D it swings back behind it. Display only."""
from math import cos, pi, sin

import numpy as np

SWING = 1.5               # s for the whole way
YAW = 140 * pi / 180      # the view ends in front of the car, at its side
AWAY, HEIGHT = 9., 2.5    # m from the middle of the car to the viewer
MIDDLE = .75              # m, height of the middle of the car
AT = 262.                 # its place on the screen, of 450


def smooth(value, start=0., end=1.):
  t = min(1., max(0., (value - start) / (end - start)))
  return t * t * (3 - 2 * t)


class ParkedView:
  def __init__(self):
    self.reset()

  def reset(self):
    self.way = 0.         # 0 driving, 1 parked
    self.parked = False

  def update(self, car, dt):
    """car: a valid carState or None. A short gap keeps the view as it is."""
    if car is not None:
      # Out of P the view goes back at once, whatever the speed is
      self.parked = car.gearShifter == 'park' and abs(car.vEgo) < .3
      if not self.parked and car.vEgo > 3.:
        self.way = 0.     # nobody waits for a picture while the car moves
    step = dt / SWING
    self.way += max(-step, min(step, float(self.parked) - self.way))
    return self.way

  @property
  def fade(self):
    return smooth(self.way, .04, .6)

  @property
  def orbit(self):
    return smooth(self.way, 0., .96)

  def screen(self, rect, camera_z, camera_height, horizon, left, top, middle):
    """The projection of scene_models.screen() from a place that moves around the car. middle: of the car, in m ahead."""
    k = self.orbit
    yaw, away = YAW * k, 1 / ((1 - k) / (middle - camera_z) + k / AWAY)  # the car grows evenly
    height = camera_height + (HEIGHT - camera_height) * k
    start = horizon + (camera_height - MIDDLE) * 740 / (middle - camera_z)
    horizon = start + (AT - start) * k - (height - MIDDLE) * 740 / away
    a, b = rect.x + rect.width * (.435 + left), rect.y + rect.height * (horizon / 450 + top)
    across, down = rect.width * .74, rect.height * 740 / 450
    c, s = cos(yaw), sin(yaw)
    turned = np.array([[c, 0, s, -s * middle], [0, 1, 0, 0], [-s, 0, c, away - c * middle], [0, 0, 0, 1]])
    return np.array([[across, 0, a, 0], [0, -down, b, down * height], [0, 0, 0, 0], [0, 0, 1, 0]]) @ turned
