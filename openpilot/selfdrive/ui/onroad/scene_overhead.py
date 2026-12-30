"""The view from above while the car waits in traffic, and stripes on the path while it brakes. Display only.

The cockpit app does the same in carrot/web/src/features/cockpit/overhead.js.
"""
WAIT = 2.           # s standing before the view rises
WAY = 1.2           # s for the whole way
AWAY = 33.          # m from the viewer to the middle of our car, seen from above
AT = 292.           # place of our car on the screen from above, of 450
FLAT = .3           # heights from above, as a part of their real size
MIDDLE = 3.65       # m, where the middle of our car is drawn

BEGIN, END = .6, .3                # m/s² of braking
STAGES = (3.2, 2.4, 1.7)           # m from stripe to stripe
HARDER = (1.5, 2.6)                # m/s², from one stage to the next
EASE, FLOW = .35, 3.               # s, m/s towards the car


def smooth(t):
  t = min(1., max(0., t))
  return t * t * (3 - 2 * t)


class Overhead:
  def __init__(self):
    self.reset()

  def reset(self):
    self.stood = self.way = 0.

  def update(self, car, dt, allowed=True):
    """car: a valid carState or None. A short gap keeps the view as it is."""
    if car is not None:
      waits = car.gearShifter == 'drive' and abs(car.vEgo) < .1
      self.stood = self.stood + dt if waits else 0.
    up = allowed and self.stood >= WAIT
    step = dt / WAY
    self.way += max(-step, min(step, float(up) - self.way))
    return self.way

  @property
  def part(self):
    return smooth(self.way)

  @property
  def heights(self):
    return 1. + (FLAT - 1.) * self.part

  def camera(self, camera_z, height, horizon, shape):
    """shape: width of the picture by its height. Far away and high up the road looks like on a map, straight ahead stays up."""
    k = self.part
    if not k:
      return camera_z, height, horizon
    before = MIDDLE - camera_z
    away = 1 / ((1 - k) / before + k / AWAY)  # the car changes its size evenly
    up = height + (.45 * shape * AWAY - height) * k
    at = horizon + height * 740 / before
    return MIDDLE - away, up, at + (AT - at) * k - up * 740 / away


class BrakeStripes:
  def __init__(self):
    self.on, self.level, self.stage, self.spacing, self.phase = False, 0., 0, STAGES[0], 0.

  def update(self, demand, dt):
    """demand: m/s² of braking, 0 without."""
    self.on = demand > (END if self.on else BEGIN)
    if self.on:
      while self.stage < 2 and demand > HARDER[self.stage]:
        self.stage += 1
      while self.stage > 0 and demand < HARDER[self.stage - 1] - .3:
        self.stage -= 1
    elif self.level == 0.:
      self.stage, self.spacing = 0, STAGES[0]
    step = dt / EASE
    self.level += max(-step, min(step, float(self.on) - self.level))
    self.spacing += (STAGES[self.stage] - self.spacing) * min(1., dt / .3)
    self.phase = (self.phase - FLOW * dt / self.spacing) % 1.
    return self.level

  def tips(self, start, end):
    """Distances of the stripes on the path."""
    if self.level <= 0.:
      return []
    first, count = start + self.phase * self.spacing, max(0, int((end - start) / self.spacing))
    return [first + i * self.spacing for i in range(count)]


def brake_demand(car, control=None):
  """What the car is asked to brake with while it drives itself, otherwise what it does. m/s²"""
  if car is None or abs(car.vEgo) < .5:
    return 0.
  if control is not None and control.longActive:
    return max(0., -control.actuators.accel)
  assisted = getattr(getattr(car, 'cruiseState', None), 'enabled', False)
  return max(0., -car.aEgo) if assisted or getattr(car, 'brakePressed', False) else 0.
