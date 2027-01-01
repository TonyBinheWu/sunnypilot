"""What is very close to our own car, drawn around it on the device and in the cockpit. Display only, nothing warns and nothing is controlled by it.

At walking pace the car's own parking sensors tell it: three zones ahead while going forward, all six in reverse. An EV6 switches them off above
about 10 km/h, in two minutes of recordings above that they were never on. From there to 60 km/h a line beside our car says that the radar or the
camera measures a vehicle closer to our side than one in the next lane is. Its distance is not good enough for more steps.

Nothing is shown while nothing is known. That is not the same as free: in 72 minutes of city traffic a vehicle right beside us was measured for
only 0.4 % of the time, and three times one was this close. Mostly only the blind spot warning knows of it, see beside_zone.py.
"""
import math

SENSED = 20 / 3.6             # m/s, the sensors are not even looked at above this
SLOW, FAST = 10 / 3.6, 62 / 3.6  # m/s between which the line may show
BESIDE = -6.5, .5             # m from the front bumper to the vehicle
HALF = .95                    # m, half of our width
WIDTH = {'truck': 1.25, 'bus': 1.25, 'van': 1., 'motorcycle': .38, 'bicycle': .38}  # half of theirs
CLOSE, CLEAR = .93, 1.13      # m between the bodies where the line comes and goes. Side by side in two lanes it is 1.5
CONFIRM, STAY = .2, .3        # s


class NearCar:
  def __init__(self):
    self.since, self.seen, self.on = {-1: None, 1: None}, {-1: -math.inf, 1: -math.inf}, {-1: False, 1: False}

  def update(self, now, car, zones, vehicles):
    """car: a valid carState or None. zones: of the parking sensors or None. vehicles: (kind or None, forward from the bumper, right, ...).

    (six levels with None for the zones that are not shown, or None), (left, right)"""
    gear = str(getattr(car, 'gearShifter', 'park'))
    shown = None
    if zones is not None and gear not in ('park', 'unknown') and car.vEgo < SENSED:
      shown = tuple(zones) if gear == 'reverse' else (*zones[:3], None, None, None)
    allowed = car is not None and gear == 'drive' and SLOW <= car.vEgo <= FAST and shown is None
    for side in (-1, 1):
      room = min((abs(y) - HALF - WIDTH.get(kind, .92) for kind, d, y, *_ in vehicles if y * side > 0 and BESIDE[0] < d < BESIDE[1]), default=9.) if allowed else 9.
      if room < (CLEAR if self.on[side] else CLOSE):
        self.since[side], self.seen[side] = now if self.since[side] is None else self.since[side], now
        self.on[side] = self.on[side] or now - self.since[side] >= CONFIRM
      elif not allowed or not 0 <= now - self.seen[side] < STAY:
        self.since[side], self.on[side] = None, False
    return shown, (self.on[-1], self.on[1])


def slow(car):
  """Whether it is worth reading the parking sensors."""
  return car is not None and car.vEgo < SENSED and str(getattr(car, 'gearShifter', 'park')) not in ('park', 'unknown')


# How it is drawn, the same as in carrot/web/src/features/cockpit/reverse_view.js. Not to scale: three bands for each zone
REAR, CORNER, FIRST, BAND, NEXT, PARTS = -2.35, .55, .22, .46, .6, 6
LEVELS = 0, 0xF2C200, 0xFF7A00, 0xE8231C
ORANGE = 0xFF9620
AHEAD, WIDER = 2.4, .4  # m that the zones in front are drawn further ahead while going forward, our own roof would hide them, and wider


def band(zone, number, ahead=0., wider=0.):
  """Pairs of (forward from the middle of the car, right), inner and outer edge. number 0 is next to the car."""
  front, side, near, middle = 1 if zone < 3 else -1, zone % 3 - 1, FIRST + number * NEXT, HALF - CORNER + wider
  rows = []
  for i in range(PARTS + 1):
    t, a = i / PARTS, .1 + i / PARTS * 1.15
    rows.append([(ahead + front * (-REAR + d), (t * 2 - 1) * (middle - .02)) if not side else
                 (ahead + front * (-REAR - CORNER + (CORNER + d) * math.cos(a)), side * (middle + (CORNER + d) * math.sin(a))) for d in (near, near + BAND)])
  return rows


def side_line(side):
  """The same for the line beside our car."""
  rows = []
  for i in range(13):
    t = i / 12
    bow = HALF + .24 + .2 * math.sin(math.pi * t)
    rows.append([(2.15 * (t * 2 - 1), side * (bow + d)) for d in (0., .17)])
  return rows


class NearView:
  """Fades on the device, and draws with the faces of the scene."""
  FADE = .25  # s

  def __init__(self):
    self.near, self.sensors, self.looked = NearCar(), None, False
    self.zones, self.level, self.sides = None, 0., {-1: 0., 1: 0.}

  def read(self, cp, car, now):
    """The zones or None. Subscribes at the first use, and only in a car that can tell them."""
    if not slow(car):
      return None
    if not self.looked and cp is not None:
      from openpilot.selfdrive.ui.parking_sensors import ParkingSensors, sensor_bus
      self.looked, bus = True, sensor_bus(cp)
      self.sensors = None if bus is None else ParkingSensors(bus)
    return self.sensors.read(now) if self.sensors is not None else None

  def update(self, now, car, zones, vehicles, dt):
    shown, sides = self.near.update(now, car, zones, vehicles)
    step = dt / self.FADE
    if shown is not None:
      self.zones = shown
    self.level = max(0., min(1., self.level + (step if shown is not None else -step)))
    for side, on in zip((-1, 1), sides, strict=True):
      self.sides[side] = max(0., min(1., self.sides[side] + (step if on else -step)))
    return shown

  def reset(self):
    self.zones, self.level, self.sides = None, 0., {-1: 0., 1: 0.}
    self.near = NearCar()

  @property
  def backing(self):
    return self.level > 0. and self.zones is not None and self.zones[3] is not None

  @property
  def key(self):
    return self.zones if self.level else None, round(self.level, 1), round(self.sides[-1], 1), round(self.sides[1], 1)

  def draw(self, strip, night):
    """strip(pairs of (forward, right), rgb, alpha)"""
    if self.level > 0. and self.zones is not None:
      for zone, level in enumerate(self.zones):
        for number in range(3) if level is not None else ():
          lit = level > 0 and number >= 3 - level
          strip(band(zone, number) if self.backing else band(zone, number, AHEAD, WIDER), LEVELS[level] if lit else 0xAAB6C2 if night else 0x4A5661, int((242 if lit else 60) * self.level))
    for side, level in self.sides.items():
      if level > 0.:
        strip(side_line(side), ORANGE, int(245 * level))
