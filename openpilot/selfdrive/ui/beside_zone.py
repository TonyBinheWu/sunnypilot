"""Shows that somebody is beside us when only the car's blind spot warning knows it.

Many cars tell with their rear corner radars that the blind spot is occupied, but not where the vehicle is. Then no vehicle can be drawn: the place
itself is marked. As soon as a sensor measures a vehicle on that side the mark goes. Display only, the car keeps warning by itself.
"""
AREA = -11., 3.      # m from the front bumper in which a drawn vehicle already shows it
SIDE = 1.2, 6.
MIDDLE = -5.         # m, where the mark is drawn
FADE = .25           # s
STAY = .6            # s, a drawn vehicle has just gone or not come yet


class BesideZones:
  def __init__(self):
    self.level, self.drawn = {-1: 0., 1: 0.}, {-1: 9., 1: 9.}

  def update(self, left, right, vehicles, dt):
    """left, right: the warnings of the car. vehicles: (forward from the bumper, right) of what is drawn."""
    for side, warned in ((-1, left), (1, right)):
      near = any(AREA[0] < d < AREA[1] and SIDE[0] < side * y < SIDE[1] for d, y in vehicles)
      self.drawn[side] = 0. if near else self.drawn[side] + dt
      step = dt / FADE
      self.level[side] += max(-step, min(step, float(bool(warned) and self.drawn[side] > STAY) - self.level[side]))
    return self.level
