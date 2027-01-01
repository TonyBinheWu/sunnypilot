"""Tells the driver how to back into a painted space: where to stop, which way to turn the wheel and how far to go. Display only.

Nothing here reaches the car. The driver steers, brakes and shifts, and has to look around.

There is no camera behind us. Once we back up, the place of the car comes from its speed and its steering angle alone. In recordings of an
EV6 that gave the turned angle of two 90 degree ways into a space within half a degree, and that of shorter ones within four.

Everything is kept in the frame of the space: u points out of it into the lane from the middle of its open end, v to the left of that.
The car is the middle of its rear axle and its heading from u. Backed in with the nose out it stands at v = 0 and heading 0.
One arc at full lock leads there: R (1 - cos(heading)) is how far along the row it has to begin.
"""
from dataclasses import dataclass, field
from math import atan, atan2, copysign, cos, degrees, hypot, pi, radians, sin, tan

from openpilot.selfdrive.ui.onroad.scene_parked import CAMERA, FREE, NEAREST, TAKEN, center, shape

NOSE, TAIL, HALF = .85, .93, .94       # m ahead of the front and behind the rear axle, half the width
WHEELS = radians(30)                   # that the front wheels turn at full lock, 480 degrees of the steering wheel of an EV6
SPARE = 1.06                           # the planned arc is this much wider than full lock, to correct on the way
BESIDE, EDGE = .28, .2                 # m: where a parked neighbour begins, from its line and from the open end
CLEAR = .2                             # m that have to stay to it
ANGLES = radians(35), radians(125)     # headings from which one arc works
FORWARD, BACKWARD = 12., 3.            # m to the place where we stop
THERE, MISSED = .2, .35                # m
STRAIGHT = radians(3)
SLOW, FAST = .06, 12 / 3.6             # m/s
LOST = 1.                              # s without the car's state
STEADY = 20.                           # degrees of the steering wheel that do not matter
SEEN = 2.                              # m ahead of the camera, where it still corrects the place of the space


def wrap(angle):
  return atan2(sin(angle), cos(angle))


@dataclass
class Pose:
  u: float
  v: float
  heading: float

  def drive(self, distance, curve):
    """distance: m, negative backwards. curve: 1/m to the left."""
    turn = distance * curve
    middle = self.heading + turn / 2
    return Pose(self.u + distance * cos(middle), self.v + distance * sin(middle), wrap(self.heading + turn))


@dataclass
class Plan:
  first: float    # m straight on until we stop, negative to back up
  arc: float      # m back at this curve
  curve: float    # 1/m to the left
  last: float     # m straight back
  swing: float    # m that the nose needs beside where the car is now
  clear: float    # m to the neighbours


class Car:
  def __init__(self, ratio, base):
    self.ratio, self.base, self.length = ratio, base, NOSE + base + TAIL
    self.axle = CAMERA - NOSE - base       # m ahead of the camera
    self.lock = degrees(WHEELS) * ratio    # degrees of the steering wheel
    self.radius = base / tan(WHEELS) * SPARE

  def curve(self, angle):
    return tan(radians(angle / self.ratio)) / self.base

  def wheel(self, curve):
    return degrees(atan(curve * self.base)) * self.ratio

  def outline(self, pose):
    c, s = cos(pose.heading), sin(pose.heading)
    for i in range(9):
      along = -TAIL + self.length * i / 8
      for side in (-HALF, HALF):
        yield pose.u + c * along - s * side, pose.v + s * along + c * side


def place(corners, car):
  """(Pose of the car, width, depth) in the frame of a space told as corners from the camera, (forward, right)."""
  angle, width, depth = shape(corners)
  x, y = center(corners)
  ends = [(x + k * cos(angle) * depth / 2, y + k * sin(angle) * depth / 2, k) for k in (-1, 1)]
  mx, my, k = min(ends, key=lambda e: abs(e[1]))      # the open end is the one nearer to our lane
  out = -atan2(k * sin(angle), k * cos(angle))        # from our heading, to the left
  dx, dy = car.axle - mx, my
  return Pose(dx * cos(out) + dy * sin(out), dy * cos(out) - dx * sin(out), wrap(-out)), width, depth


def stand(car, depth):
  """u of the rear axle when the car is in the middle of the space."""
  return -depth / 2 - (car.length / 2 - TAIL)


def plan(pose, width, depth, car):
  """The way in, or the reason why there is none: 'angle', 'far', 'near' (too close to the row) or 'narrow'."""
  side, turn, v = copysign(1, pose.heading), abs(pose.heading), pose.v * copysign(1, pose.heading)
  if width / 2 + BESIDE - HALF < CLEAR:
    return 'narrow'
  if not ANGLES[0] <= turn <= ANGLES[1]:
    return 'angle'
  first = (car.radius * (1 - cos(turn)) - v) / sin(turn)
  if not -BACKWARD <= first <= FORWARD:
    return 'far'
  start = pose.drive(first, 0)
  end = start.u - car.radius * sin(turn)
  last = end - stand(car, depth)
  if last < 0:
    return 'near'
  result = Plan(first, car.radius * turn, side / car.radius, last, 0., 9.)
  widest = max(u for u, _ in car.outline(start))
  for here in path(start, result, 30):
    for u, w in car.outline(here):
      result.swing = max(result.swing, u - widest)
      if u < -EDGE:
        result.clear = min(result.clear, width / 2 + BESIDE - abs(w))
  return result if result.clear >= CLEAR else 'near'


def path(start, way, steps):
  here = start
  yield here
  for distance, curve in ((way.arc, way.curve), (way.last, 0.)):
    for _ in range(steps):
      here = here.drive(-distance / steps, curve)
      yield here


@dataclass
class ParkingGuide:
  """One for all screens. update() with every new state of the car, start() and stop() by the driver."""
  car: Car | None = None
  phase: str | None = None   # forward, steer, back, straighten, straight, done
  ended: str | None = None   # why it stopped by itself
  pose: Pose | None = None
  width: float = 0.
  depth: float = 0.
  way: Plan | None = None
  row: list = field(default_factory=list)
  offers: list = field(default_factory=list)
  reason: str | None = None  # why no free space can be offered
  last: float | None = None
  seen: float = 0.
  angle: float = 0.
  before: tuple | None = None

  def offer(self, spaces):
    """Free spaces {number: Row} that one arc leads into, the one with the shortest way first."""
    found, self.reason = [], None
    for number, row in spaces.items():
      if self.car is not None and row.state in (FREE, NEAREST):
        pose, width, depth = place(row.corners, self.car)
        way = plan(pose, width, depth, self.car)
        if isinstance(way, Plan):
          found.append((abs(way.first), number))
        elif self.reason is None or row.state == NEAREST:
          self.reason = way
    self.offers = [number for _, number in sorted(found)]
    return self.offers

  def start(self, number, spaces):
    if self.car is None or number not in self.offer(spaces):
      return False
    self._look(spaces[number].corners, spaces)
    self.way = plan(self.pose, self.width, self.depth, self.car)
    self.phase, self.ended, self.before = 'forward', None, None
    return True

  def stop(self, why=None):
    self.phase, self.ended = None, why

  def _look(self, corners, spaces):
    self.pose, self.width, self.depth = place(corners, self.car)
    self.corners, self.row = corners, []
    mine = center(corners)
    for other in spaces.values():
      if hypot(center(other.corners)[0] - mine[0], center(other.corners)[1] - mine[1]) < 1:
        continue
      there, _, depth = place(other.corners, self.car)
      # Where its open end is in our frame
      turn = self.pose.heading - there.heading
      u, v = self.pose.u - there.u * cos(turn) + there.v * sin(turn), self.pose.v - there.u * sin(turn) - there.v * cos(turn)
      if abs(u) < 12 and abs(v) < 12:
        self.row.append([round(u, 2), round(v, 2), round(wrap(turn), 3), round(depth, 2), other.state == TAKEN])

  def update(self, now, speed, angle, gear, spaces):
    """speed: m/s, negative backwards. angle: degrees of the steering wheel to the left, None without a valid state of the car."""
    if self.last is not None and now - self.last > LOST and self.phase:
      self.stop('lost')
    if angle is None or self.car is None:
      return
    dt = 0. if self.last is None or now - self.last > LOST else now - self.last
    self.last = now
    if self.phase is None:
      self.before = None
      return
    speed = 0. if abs(speed) < SLOW else speed
    if self.before is not None:  # the middle between two states
      self.pose = self.pose.drive((speed + self.before[0]) / 2 * dt, self.car.curve((angle + self.before[1]) / 2))
    self.before, self.angle = (speed, angle), angle
    if abs(speed) > FAST:
      return self.stop('fast')
    if gear == 'park' and self.phase != 'forward':
      return self.stop('parked' if self.phase in ('straight', 'done') else 'stopped')
    if self.phase == 'forward' and gear != 'reverse':
      self._see(spaces)
    self._step(speed, gear)

  def _see(self, spaces):
    """The cameras still correct the place of a space ahead of us."""
    for other in spaces.values():
      pose, width, depth = place(other.corners, self.car)
      if center(other.corners)[0] > SEEN and hypot(pose.u - self.pose.u, pose.v - self.pose.v) < .9 and abs(wrap(pose.heading - self.pose.heading)) < .3:
        if other.state == TAKEN:
          return self.stop('taken')
        return self._look(other.corners, spaces)

  def _step(self, speed, gear):
    if self.phase is None:
      return
    pose, standing = self.pose, speed == 0
    turn, side = abs(pose.heading), copysign(1, pose.heading)
    if self.phase in ('forward', 'steer'):
      way = plan(pose, self.width, self.depth, self.car)
      if not isinstance(way, Plan):
        return self.stop(way)
      self.way = way
      if self.phase == 'forward' and standing and abs(way.first) < THERE + .1:
        self.phase = 'steer'
      elif self.phase == 'steer' and abs(way.first) > MISSED and gear != 'reverse':
        self.phase = 'forward'
      elif self.phase == 'steer' and gear == 'reverse' and speed < 0:
        self.phase = 'back'
    elif self.phase == 'back':
      v = pose.v * side
      if turn < STRAIGHT:
        self.phase = 'straighten'
      else:
        need = v / (1 - cos(turn))  # the radius that ends in the middle from here
        if need < self.car.radius / SPARE and self.car.radius * (1 - cos(turn)) - v > MISSED:
          self.phase = 'forward'  # it does not fit any more: a little forward and again
          return self._step(speed, gear)
        radius = max(need, self.car.radius / SPARE)
        self.way = Plan(0., min(radius, 30.) * turn, side / radius, max(0., pose.u - min(radius, 30.) * sin(turn) - stand(self.car, self.depth)), 0., 0.)
    elif self.phase == 'straighten':
      if abs(self.angle) < STEADY:
        self.phase = 'straight'
    if self.phase in ('straighten', 'straight'):
      self.way = Plan(0., 0., 0., max(0., pose.u - stand(self.car, self.depth)), 0., 0.)
      if self.phase == 'straight' and self.way.last < .12:
        self.phase = 'done'

  def shared(self, zones):
    """What the screens show."""
    if self.phase is None:
      return {'phase': None, 'ended': self.ended, 'offers': self.offers[:6], 'reason': self.reason}
    pose, way, car = self.pose, self.way, self.car
    target = {'steer': car.wheel(way.curve), 'back': car.wheel(way.curve)}.get(self.phase, 0.)
    target = max(-car.lock, min(car.lock, target))
    left = {'forward': way.first, 'back': way.arc, 'straight': way.last}.get(self.phase)
    start = pose.drive(way.first, 0) if self.phase == 'forward' else pose
    rows = [[round(p.u, 2), round(p.v, 2), round(p.heading, 3)] for p in path(start, way, 10)]
    close = zones is not None and max(zones[3:] if self.phase not in ('forward',) or way.first < 0 else zones[:3]) == 3
    return {'phase': self.phase, 'ended': None, 'pose': [round(pose.u, 3), round(pose.v, 3), round(pose.heading, 4)], 'start': rows[0], 'way': rows,
            'width': round(self.width, 2), 'depth': round(self.depth, 2), 'row': self.row[:12], 'base': car.base, 'angle': round(self.angle),
            'target': round(target), 'full': abs(target) > .85 * car.lock, 'steady': abs(self.angle - target) < STEADY,
            'left': None if left is None else round(left, 1), 'swing': round(way.swing, 1), 'close': close, 'zones': zones,
            'crooked': self.phase in ('straight', 'done') and (abs(pose.v) > .35 or abs(pose.heading) > radians(6))}


def side_of(pose):
  """Which way the space is from the driver's view before the turn."""
  return 'left' if 0 < pose.heading < pi else 'right'
