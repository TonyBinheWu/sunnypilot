"""Which vehicle stands in which parking space, for the 3D scene of the device and the cockpit app. Display only.

A sensor tells where a vehicle is, hardly ever which way a parked one points. The space tells: the car is drawn in the middle of it, along its
long sides. A space whose paint is hidden under a car is added next to the painted ones, or below three and more cars that stand side by side.
Only a space that was looked at and showed no vehicle is called free, and one that was taken stays so while it is out of sight.
"""
from dataclasses import dataclass, field
from math import atan2, cos, hypot, pi, radians, sin

from openpilot.selfdrive.ui.onroad.scene_parking import FORGET, SLOW, moved

MARKED, TAKEN, NEAREST, FREE = range(4)
CAMERA = 1.52             # m behind the front bumper
OWN_CENTER = -.83         # m, the middle of our own car from the camera
HALF = {'car': (2.3, .9), 'van': (2.5, 1.), 'truck': (2.6, 1.), 'bus': (2.6, 1.), 'motorcycle': (1.05, .4), 'bicycle': (.9, .3)}  # length, width
VIEW, NEAR, FAR = radians(42), 3.5, 14.  # what the cameras surely cover
LOOKED = 1.5              # s in view without a vehicle before a space counts as free, or is given free again
DWELL = .6                # s in a space before a vehicle is turned into it
KEPT, RANGE = 60., 17.    # s and m that an added space stays
REACH = 12.               # m to the nearest free space
PITCH, EVEN = (2.1, 3.3), .5  # m between cars side by side, and how much it may differ
BESIDE = 3.6              # m, nearer to our way there is traffic
DEPTH = 5.3
MOST = 24


def center(corners):
  return sum(x for x, _ in corners) / 4, sum(y for _, y in corners) / 4


def shape(corners):
  """Direction of the long sides, distance between them, and their length."""
  (a, b, c, d) = corners
  one, two = ((b[0] - a[0] + c[0] - d[0]) / 2, (b[1] - a[1] + c[1] - d[1]) / 2), ((d[0] - a[0] + c[0] - b[0]) / 2, (d[1] - a[1] + c[1] - b[1]) / 2)
  long, short = (one, two) if hypot(*one) >= hypot(*two) else (two, one)
  depth = max(.1, hypot(*long))
  angle = atan2(long[1], long[0])
  return angle, abs(long[0] * short[1] - long[1] * short[0]) / depth, depth


def middle(kind, x, y, angle):
  """Middle of a vehicle that stands at this angle. x: from the camera, to its near end ahead of our bumper and to its middle behind it."""
  length, width = HALF.get(kind, HALF['car'])
  return x + (length * abs(cos(angle)) + width * abs(sin(angle)) if x >= CAMERA else 0.), y


def fits(corners, kind, x, y):
  """How well a vehicle stands in a space: 0 in its middle, None outside."""
  angle, width, depth = shape(corners)
  (px, py), (cx, cy) = middle(kind, x, y, angle), center(corners)
  along, across = (px - cx) * cos(angle) + (py - cy) * sin(angle), (py - cy) * cos(angle) - (px - cx) * sin(angle)
  if abs(across) > width / 2 + .2 or abs(along) > depth / 2 + .5:
    return None
  return abs(across) / width + abs(along) / depth


@dataclass
class Memory:
  kind: str | None = None  # of the vehicle in it
  since: float = 0.        # it stands there
  seen: float = 0.
  clear: float = 0.        # s looked at without one
  turned: bool = False     # the front is at the other end of the long sides
  known: bool = False      # the front was measured
  ready: bool = False      # it has stood there long enough


@dataclass
class Row:
  """What a screen shows. vehicle: (kind, forward and right of its middle from the camera, angle to the right)."""
  corners: list
  state: int
  vehicle: tuple | None = None


@dataclass
class Added:
  corners: list
  born: float
  seen: float
  base: tuple | None = None  # number of a painted space and the step from it


@dataclass
class ParkingLot:
  memory: dict = field(default_factory=dict)
  added: dict = field(default_factory=dict)
  number: int = 0
  last: float | None = None

  def reset(self):
    self.memory, self.added, self.last = {}, {}, None

  def arrange(self, painted, vehicles, now, speed, turn):
    """painted: {number: corners} as shown now. vehicles: (kind, forward, right, angle or None), from the camera. turn: rad/s to the left.
    Returns ({number: Row}, indices of the vehicles that are drawn in a space)."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 1.5 or abs(speed) > FORGET:
      self.reset()
      dt = 0.
    self.last = now
    if abs(speed) > FORGET:
      return {number: Row(corners, MARKED) for number, corners in painted.items()}, set()
    painted = dict(list(painted.items())[:MOST])
    self._carry(painted, now, speed * dt, turn * dt)
    spaces = {**painted, **{n: o.corners for n, o in self.added.items()}}
    pairs = self._pairs(spaces, vehicles)
    if abs(speed) <= SLOW:
      left = [i for i in range(len(vehicles)) if i not in pairs]
      if self._beside_painted(painted, spaces, vehicles, left, now) | self._side_by_side(spaces, vehicles, left, now):
        spaces = {**painted, **{n: o.corners for n, o in self.added.items()}}
        pairs = self._pairs(spaces, vehicles)
    holder = {number: i for i, number in pairs.items()}
    rows, drawn = {}, set()
    self.memory = {n: m for n, m in self.memory.items() if n in spaces}
    for number, corners in spaces.items():
      m = self.memory.setdefault(number, Memory())
      self._remember(m, corners, vehicles[holder[number]] if number in holder else None, now, dt)
      if number in self.added:
        if m.kind is None:  # nothing is known of a space without paint and without a car
          del self.added[number]
          continue
        if not m.ready:
          continue
      vehicle = None
      if m.kind is not None and m.ready:
        angle = shape(corners)[0] + (pi if m.turned else 0.)
        vehicle = m.kind, *center(corners), atan2(sin(angle), cos(angle))
        if number in holder:
          drawn.add(holder[number])
      rows[number] = Row(corners, TAKEN if m.kind is not None else FREE if m.clear >= LOOKED else MARKED, vehicle)
    # Two readings of one car: the second would be drawn into the first
    for i, (kind, x, y, _) in enumerate(vehicles):
      if i not in pairs and any(r.vehicle and fits(r.corners, kind, x, y) is not None for r in rows.values()):
        drawn.add(i)
    free = []
    for number, row in rows.items():
      x, y = center(row.corners)
      if row.state == FREE:
        if hypot(x - OWN_CENTER, y) < 1.6:  # we stand in it
          row.state = MARKED
        elif hypot(x, y) < REACH:
          free.append((hypot(x, y), number))
    if free:
      rows[min(free)[1]].state = NEAREST
    return rows, drawn

  def _carry(self, painted, now, travel, turn):
    for number, o in list(self.added.items()):
      o.corners = moved(o.corners, travel, turn)
      if o.base is not None and o.base[0] in painted:
        base, step = o.base
        again = min((self._shifted(painted, base, count) for count in (step, -step)), key=lambda c, o=o: apart(c, o.corners))
        if apart(again, o.corners) < 1.3:
          o.corners = again
      twin = next((n for n, corners in painted.items() if apart(corners, o.corners) < 1.3), None)
      if twin is not None:  # its paint has come into sight
        if number in self.memory and self.memory.get(twin, Memory()).kind is None:
          m, a, b = self.memory[number], shape(o.corners)[0], shape(painted[twin])[0]
          if cos(a - b) < 0:
            m.turned = not m.turned
          self.memory[twin] = m
        del self.added[number]
      elif now - o.seen > KEPT or hypot(*center(o.corners)) > RANGE:
        del self.added[number]

  def _pairs(self, spaces, vehicles):
    """{vehicle: space}, each once, the best first."""
    found = []
    for i, (kind, x, y, _) in enumerate(vehicles):
      for number, corners in spaces.items():
        cost = fits(corners, kind, x, y)
        if cost is not None:
          m = self.memory.get(number)
          found.append((cost - (.25 if m is not None and m.kind is not None else 0.), i, number))
    result, used = {}, set()
    for _, i, number in sorted(found):
      if i not in result and number not in used:
        result[i] = number
        used.add(number)
    return result

  def _remember(self, m, corners, vehicle, now, dt):
    x, y = center(corners)
    if vehicle is not None:
      kind, _, _, heading = vehicle
      kind = 'van' if kind in ('truck', 'bus') else kind  # as long as the space allows
      angle = shape(corners)[0]
      if m.kind is None:
        m.since, m.ready = now, False
        m.turned, m.known = cos(angle) * x + sin(angle) * y < 0, False  # nose first until something else is measured
      m.kind, m.seen, m.clear = kind, now, 0.
      m.ready = m.ready or now - m.since >= DWELL
      if heading is not None and not m.known and abs(cos(heading - angle)) > .8:
        m.turned, m.known = cos(heading - angle) < 0, True
      return
    if m.kind is not None and not m.ready:
      m.kind = None if now - m.seen > .5 else m.kind
      return
    if NEAR < x < FAR and abs(atan2(y, x)) < VIEW:
      m.clear += dt
      if m.kind is not None and m.clear >= LOOKED:
        m.kind, m.clear, m.ready = None, 0., False

  def _add(self, corners, now, base=None):
    if len(self.added) < MOST:
      self.number = self.number % 9999 + 1
      self.added[-self.number] = Added(corners, now, now, base)

  def _step(self, painted, number):
    """From a space to its neighbour in the row, as a second painted one shows it, else side by side."""
    corners = painted[number]
    angle, width, depth = shape(corners)
    x, y = center(corners)
    behind = None
    for other, there in painted.items():
      if other == number or abs(cos(shape(there)[0] - angle)) < .97:
        continue
      a, b = center(there)
      dx, dy = a - x, b - y
      across = abs(dy * cos(angle) - dx * sin(angle))
      if abs(across - width) < .5 and hypot(dx, dy) < width + 2.5:
        return dx, dy
      if across < .5 and abs(hypot(dx, dy) - depth) < .8:
        behind = dx, dy
    return behind or (-width * sin(angle), width * cos(angle))

  def _shifted(self, painted, number, count):
    dx, dy = self._step(painted, number)
    return [(x + count * dx, y + count * dy) for x, y in painted[number]]

  def _beside_painted(self, painted, spaces, vehicles, left, now):
    changed = False
    for i in left:
      kind, x, y, _ = vehicles[i]
      best = None
      for number in painted:
        for count in (-1, 1, -2, 2, -3, 3):
          corners = self._shifted(painted, number, count)
          cost = fits(corners, kind, x, y)
          if cost is None or cost > .55 or any(apart(corners, other) < 1.7 for other in chain_corners(spaces, self.added)):
            continue
          if best is None or (abs(count), cost) < best[:2]:
            best = abs(count), cost, number, count, corners
      if best is not None:
        self._add(best[4], now, (best[2], best[3]))
        changed = True
    return changed

  def _side_by_side(self, spaces, vehicles, left, now):
    """Cars are longer than these steps: they cannot stand one behind the other."""
    changed = False
    for side in (-1, 1):
      cars = sorted((vehicles[i][1], vehicles[i][2]) for i in left if vehicles[i][0] in ('car', 'van') and side * vehicles[i][2] > BESIDE
                    and vehicles[i][1] > CAMERA)
      for one, two, three in zip(cars, cars[1:], cars[2:], strict=False):
        a, b = (two[0] - one[0], two[1] - one[1]), (three[0] - two[0], three[1] - two[1])
        if not all(PITCH[0] <= hypot(*step) <= PITCH[1] for step in (a, b)) or hypot(a[0] - b[0], a[1] - b[1]) > EVEN:
          continue
        dx, dy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        if abs(atan2(dy, dx)) > radians(30):
          continue
        length = hypot(dx, dy)
        away = -dy / length * side, dx / length * side
        for x, y in (one, two, three):
          x += HALF['car'][1]
          near, far = ((x - away[0] * DEPTH / 2, y - away[1] * DEPTH / 2), (x + away[0] * DEPTH / 2, y + away[1] * DEPTH / 2))
          corners = [(near[0] - dx / 2, near[1] - dy / 2), (far[0] - dx / 2, far[1] - dy / 2),
                     (far[0] + dx / 2, far[1] + dy / 2), (near[0] + dx / 2, near[1] + dy / 2)]
          if not any(apart(corners, other) < 1.7 for other in chain_corners(spaces, self.added)):
            self._add(corners, now)
            changed = True
    return changed


def chain_corners(spaces, added):
  yield from spaces.values()
  for o in added.values():
    yield o.corners


def apart(a, b):
  (x, y), (u, v) = center(a), center(b)
  return hypot(x - u, y - v)


def merged(vehicles):
  """The same car reported by several sensors counts once. The first one stays."""
  result = []
  for row in vehicles:
    if not any(abs(row[1] - o[1]) < 1.8 and abs(row[2] - o[2]) < 1.2 for o in result):
      result.append(row)
  return result
