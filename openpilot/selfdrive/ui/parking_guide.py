"""Tells the driver how to back into a painted space: where to stop, which way to turn the wheel and how far to go. Display only.

Nothing here reaches the car. The driver steers, brakes and shifts, and has to look around.

There is no camera behind us. Once we back up, the place of the car comes from its speed and its own yaw rate sensor, or from the steering angle
where that is not heard. In 15 slow turns of an EV6 the sensor was 1.4 degrees off on average and the steering angle 6, see parking_sensors.py.

Everything is kept in the frame of the space: u points out of it into the lane from the middle of its open end, v to the left of that.
The car is the middle of its rear axle and its heading from u. Backed in with the nose out it stands at v = 0 and heading 0.
One arc leads there: R (1 - cos(heading)) is how far along the row it has to begin. Where we are too close to the row for that, the nose is swung
out into the lane first. That move ahead is after andy741217's park_guide.py (carrotpilot KSDV1, 0b88a300).

A space without any paint can be kept instead: where the car stands in P becomes the space, the driver goes out, and the same steps lead back into it
(after c3035080 there). All that is known of it then is how we have moved since, nothing about what stands in it by now.
"""
from dataclasses import dataclass, field
from math import atan, atan2, copysign, cos, degrees, hypot, pi, radians, sin, tan

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_parked import CAMERA, FREE, NEAREST, TAKEN, center, shape

NOSE, TAIL, HALF = .85, .93, .94       # m ahead of the front and behind the rear axle, half the width
WHEELS = radians(30)                   # that the front wheels turn at full lock, 480 degrees of the steering wheel of an EV6
SPARE = 1.06                           # the planned arc is this much wider than full lock, to correct on the way
BESIDE, EDGE = .28, .2                 # m: where a parked neighbour begins, from its line and from the open end
CLEAR = .2                             # m that have to stay to it
ANGLES = radians(35), radians(125)     # headings from which we drive straight on to where one arc works
LEAST = radians(15)                    # heading from which an arc still makes sense after a move ahead
BENDS = .4, .7, 1.                     # of the tightest turn, to swing the nose out
SWINGS = .4, 6.                        # m ahead while the nose swings
LANE = 3.2                             # m that the nose may come out further than now
LONGEST = 12.                          # m of one arc
TRIES = 2                              # starts of each move ahead that are looked at closely
FORWARD, BACKWARD = 12., 3.            # m to the place where we stop
CAME = 6.                              # m back where we have just come from, out of a kept space
THERE, MISSED = .2, .35                # m
STRAIGHT = radians(3)
ENDING, LEVEL = radians(6), radians(1.5)  # of an arc back: the wheel stays from here on, and where the driver stops to straighten it
SLOW, FAST = .06, 12 / 3.6             # m/s
LOST, STILL = 1., 5.                   # s without the car's state, and where it stands before and after
STEADY = 20.                           # degrees of the steering wheel that do not matter
KEPT = 2.5, 5.2                       # m: width and depth of a space that is only the place where the car stood
AWAY = 60.                             # m driven since then, where its place is not good enough any more
UNSURE = 2.                            # m without the yaw rate sensor
RETRY = 'near', 'angle', 'far', 'fast', 'stopped'  # a kept space stays after these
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

  def turned(self, distance, turn):
    """The same with the turn as a sensor told it, rad to the left."""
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
  bend: float = 0.   # 1/m to the left, to swing the nose out after the straight part
  ahead: float = 0.  # m with that bend


class Car:
  def __init__(self, ratio, base):
    self.ratio, self.base, self.length = ratio, base, NOSE + base + TAIL
    self.axle = CAMERA - NOSE - base       # m ahead of the camera
    self.lock = degrees(WHEELS) * ratio    # degrees of the steering wheel
    self.radius = base / tan(WHEELS) * SPARE
    self.points = np.array([(-TAIL + self.length * i / 8, side) for i in range(9) for side in (-HALF, HALF)])

  def curve(self, angle):
    return tan(radians(angle / self.ratio)) / self.base

  def wheel(self, curve):
    return degrees(atan(curve * self.base)) * self.ratio

  def outlines(self, poses):
    """u and v of points all around the car, one row for each pose"""
    u, v, h = np.array([(p.u, p.v, p.heading) for p in poses]).T[:, :, None]
    c, s = np.cos(h), np.sin(h)
    return u + c * self.points[:, 0] - s * self.points[:, 1], v + s * self.points[:, 0] + c * self.points[:, 1]

  def outline(self, pose):
    u, v = self.outlines([pose])
    return list(zip(u[0], v[0], strict=True))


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


def moves(pose, way, steps=12):
  """Where the car is on its way, the moves ahead included."""
  here = pose
  yield here
  for distance, curve in ((way.first, 0.), (way.ahead, way.bend)):
    for _ in range(steps if distance else 0):
      here = here.drive(distance / steps, curve)
      yield here


def path(start, way, steps):
  """The way back from where it starts."""
  here = start
  yield here
  for distance, curve in ((way.arc, way.curve), (way.last, 0.)):
    for _ in range(steps):
      here = here.drive(-distance / steps, curve)
      yield here


def begin(pose, way):
  """Where we stop to back up."""
  return pose.drive(way.first, 0.).drive(way.ahead, way.bend)


def measure(pose, way, width, car, steps=24):
  """Fills in the room to the neighbours and what the nose needs in the lane. Every place beside the space counts as taken."""
  u, v = car.outlines([*moves(pose, way), *path(begin(pose, way), way, steps)])
  way.swing = float(max(0., u.max() - u[0].max()))
  inside = np.abs(v[u < -EDGE])
  way.clear = float(width / 2 + BESIDE - inside.max()) if inside.size else 9.
  return way


def arc_back(u, v, turn, depth, car, tightest):
  """(radius, m of the arc, m straight) from here into the space, heading and v mirrored to the left. None when one arc does not do it."""
  need = v / (1 - cos(turn)) if turn > STRAIGHT else 0.
  if need < tightest or need * turn > LONGEST:
    return None
  last = u - need * sin(turn) - stand(car, depth)
  return (need, need * turn, last) if last >= 0 else None


def back_from(pose, width, depth, car):
  """The way back from where we stand, at full lock if it has to be, or the reason why there is none."""
  side, turn = copysign(1, pose.heading), abs(pose.heading)
  tightest = car.radius / SPARE
  found = arc_back(pose.u, max(pose.v * side, min(tightest * (1 - cos(turn)), pose.v * side + THERE)), turn, depth, car, tightest * .999)
  if found is None:
    return 'near'
  way = measure(pose, Plan(0., found[1], side / found[0], found[2], 0., 0.), width, car)
  return way if way.clear >= CLEAR / 2 else 'near'


def straight_on(pose, width, depth, car, backward=BACKWARD):
  """Straight ahead, then one arc back."""
  side, turn, v = copysign(1, pose.heading), abs(pose.heading), pose.v * copysign(1, pose.heading)
  if not ANGLES[0] <= turn <= ANGLES[1]:
    return 'angle'
  first = (car.radius * (1 - cos(turn)) - v) / sin(turn)
  if not -backward <= first <= FORWARD:
    return 'far'
  last = pose.u + first * cos(turn) - car.radius * sin(turn) - stand(car, depth)
  if last < 0:
    return 'near'
  way = measure(pose, Plan(first, car.radius * turn, side / car.radius, last, 0., 0.), width, car)
  return way if way.clear >= CLEAR else 'near'


def swing_out(pose, width, depth, car):
  """Ahead with the nose into the lane first. The shortest way with enough room, or None."""
  side, turn, v = copysign(1, pose.heading), abs(pose.heading), pose.v * copysign(1, pose.heading)
  if turn > ANGLES[1]:
    return None
  nose = pose.u + cos(turn) * (car.base + NOSE)
  found, tried = [], {}
  for i in range(int(FORWARD / .5)):
    first = i * .5
    for share in BENDS:
      bend = share / car.radius
      for k in range(int((SWINGS[1] - SWINGS[0]) / .4) + 1):
        ahead = SWINGS[0] + k * .4
        if tried.get((share, k), 0) >= TRIES:
          continue
        here = Pose(pose.u + first * cos(turn), v + first * sin(turn), turn).drive(ahead, -bend)
        if here.heading < LEAST:
          break
        back = arc_back(here.u, here.v, here.heading, depth, car, car.radius)
        if back is not None:
          tried[share, k] = tried.get((share, k), 0) + 1
          out = here.u + cos(here.heading) * (car.base + NOSE) - nose
          found.append((first + ahead + 1.5 * out, first, ahead, -bend * side, back))
  for _, first, ahead, bend, (radius, arc, last) in sorted(found, key=lambda o: o[0]):
    way = measure(pose, Plan(first, arc, side / radius, last, 0., 0., bend, ahead), width, car)
    if way.clear >= CLEAR and way.swing <= LANE:
      return way
  return None


def plan(pose, width, depth, car, backward=BACKWARD):
  """The way in, or the reason why there is none: 'angle', 'far', 'near' (too close to the row) or 'narrow'."""
  if width / 2 + BESIDE - HALF < CLEAR:
    return 'narrow'
  way = straight_on(pose, width, depth, car, backward)
  return way if isinstance(way, Plan) else swing_out(pose, width, depth, car) or way


@dataclass
class ParkingGuide:
  """One for all screens. update() with every new state of the car, start() and stop() by the driver."""
  car: Car | None = None
  phase: str | None = None   # forward, turn, swing, steer, back, straighten, straight, done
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
  left: float = 0.           # m of the move ahead
  can_keep: bool = False     # the car stands in P and tells its yaw rate
  kept: bool = False         # the space is the place where the car stood
  driven: float = 0.         # m since then
  unsensed: float = 0.
  hint: str = 'out'          # while the driver is on the way out: out, turn, stop, ready, ahead, behind or why it does not work
  better: float | None = None  # m ahead, negative back, to where it works
  side: int = -1
  known: dict = field(default_factory=dict)  # the last plan for each space, they are not free

  def offer(self, spaces):
    """Free spaces {number: Row} that one arc leads into, the one with the shortest way first."""
    found, self.reason = [], None
    for number, row in spaces.items():
      if self.car is not None and row.state in (FREE, NEAREST):
        way = self._planned(number, *place(row.corners, self.car))
        if isinstance(way, Plan):
          found.append((abs(way.first) + way.ahead, number))
        elif self.reason is None or row.state == NEAREST:
          self.reason = way
    self.offers = [number for _, number in sorted(found)]
    return self.offers

  def _planned(self, number, pose, width, depth):
    was = self.known.get(number)
    if was is None or hypot(was[0].u - pose.u, was[0].v - pose.v) > .25 or abs(wrap(was[0].heading - pose.heading)) > .03 or abs(was[1] - width) > .05:
      if len(self.known) > 40:
        self.known.clear()
      was = self.known[number] = pose, width, plan(pose, width, depth, self.car)
    return was[2]

  def start(self, number, spaces):
    if self.car is None or number not in self.offer(spaces):
      return False
    self._look(spaces[number].corners, spaces)
    self.ended, self.before, self.kept = None, None, False
    self._again()
    return self.phase is not None

  def keep(self):
    """The place where the car stands now is the space to come back to."""
    if self.car is None or not self.can_keep or self.phase is not None:
      return False
    self.width, self.depth = KEPT
    self.pose, self.row = Pose(stand(self.car, self.depth), 0., 0.), []
    self.kept, self.ended, self.before, self.driven, self.unsensed, self.side = True, None, None, 0., 0., -1
    self._out()
    return True

  def back(self):
    """Into the kept space from here."""
    if self.phase != 'kept' or self.hint != 'ready':
      return False
    self._again()
    return self.phase != 'kept'

  def again(self):
    """Out once more, after it has led into the kept space."""
    if self.phase != 'done' or not self.kept:
      return False
    self._out()
    return True

  def _out(self):
    self.phase, self.way, self.hint, self.better = 'kept', None, 'out', None

  def stop(self, why=None):
    if self.kept and self.phase != 'kept' and why in RETRY:
      return self._out()  # its place is still known
    self.phase, self.ended, self.kept = None, why, False

  def _again(self):
    """A new way in from where we are."""
    way = plan(self.pose, self.width, self.depth, self.car, CAME if self.kept else BACKWARD)
    if not isinstance(way, Plan):
      return self.stop(way)
    self.way, self.left = way, way.first
    self.phase = 'forward' if abs(way.first) >= THERE or not way.ahead else 'turn'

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

  def update(self, now, speed, angle, gear, spaces, turned=None):
    """speed: m/s, negative backwards. angle: degrees of the steering wheel to the left, None without a valid state of the car.
    turned: rad to the left since the last call by a sensor, None without one."""
    still = self.phase in ('kept', 'done') and abs(speed) < SLOW and (self.before is None or self.before[0] == 0)
    if self.last is not None and now - self.last > (STILL if still else LOST) and self.phase:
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
      distance, curve = (speed + self.before[0]) / 2 * dt, self.car.curve((angle + self.before[1]) / 2)
      # A sensor that turns the other way than the steering wheel, or much more, is not believed
      steered = distance * curve
      sensed = turned is not None and abs(turned) < .01 + 3 * abs(steered) and (turned * steered >= 0 or min(abs(turned), abs(steered)) < .002)
      self.pose = self.pose.turned(distance, turned) if sensed else self.pose.drive(distance, curve)
      self.left -= distance
      self.driven += abs(distance)
      self.unsensed = self.unsensed + abs(distance) if turned is None else 0.
    moved = speed != 0 or self.before is not None and self.before[0] != 0
    self.before, self.angle = (speed, angle), angle
    if self.phase == 'kept':
      return self._wait(speed, moved)
    if abs(speed) > FAST:
      return self.stop('fast')
    if self.kept and (self.phase == 'done' or gear == 'park' and self.phase == 'straight'):
      self.phase = 'done'  # stays, with how far off it is, until the car leaves
      return self.stop() if gear == 'drive' and speed > 0 else None
    if gear == 'park' and self.phase not in ('forward', 'turn'):
      return self.stop('parked' if self.phase in ('straight', 'done') else 'stopped')
    if self.phase == 'forward' and gear != 'reverse':
      self._see(spaces)
    self._step(speed, gear)

  def _wait(self, speed, moved):
    """On the way out of the kept space, by the driver alone."""
    pose, turn = self.pose, abs(self.pose.heading)
    if self.driven > AWAY:
      return self.stop('away')
    if self.unsensed > UNSURE:
      return self.stop('unsure')
    out = pose.u - stand(self.car, self.depth)
    if out < -1.:
      return self.stop('inward')  # the nose is at the closed end
    if turn > .25:
      self.side = 1 if pose.heading > 0 else -1
    if not moved and self.hint not in ('out', 'turn', 'stop'):
      return  # nothing has changed
    self.way, self.better = None, None
    if turn < ANGLES[0]:
      self.hint = 'out' if out < 3. else 'turn'
    elif speed != 0:
      self.hint = 'stop'
    else:
      way = plan(pose, self.width, self.depth, self.car, CAME)
      if isinstance(way, Plan):
        self.hint, self.way = 'ready', way
        return
      self.hint = way
      for far in (1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 8, -8, 10, -10):
        if isinstance(straight_on(pose.drive(far, 0.), self.width, self.depth, self.car), Plan):
          self.hint, self.better = 'ahead' if far > 0 else 'behind', abs(far)
          return

  def _see(self, spaces):
    """The cameras still correct the place of a space ahead of us."""
    for other in spaces.values():
      pose, width, depth = place(other.corners, self.car)
      if center(other.corners)[0] > SEEN and hypot(pose.u - self.pose.u, pose.v - self.pose.v) < .9 and abs(wrap(pose.heading - self.pose.heading)) < .3:
        if other.state == TAKEN:
          return self.stop('taken')
        return None if self.kept else self._look(other.corners, spaces)

  def _step(self, speed, gear):
    if self.phase is None:
      return
    pose, standing = self.pose, speed == 0
    turn, side = abs(pose.heading), copysign(1, pose.heading)
    if self.phase == 'forward':
      if not self.way.ahead:  # the place to stop moves with what the cameras see
        way = straight_on(pose, self.width, self.depth, self.car, CAME if self.kept else BACKWARD)
        if not isinstance(way, Plan):
          return self._again()
        self.way, self.left = way, way.first
      if standing and abs(self.left) < THERE + .1:
        self.phase = 'turn' if self.way.ahead else 'steer'
      elif self.way.ahead and self.left < -MISSED:
        return self._again()
    elif self.phase == 'turn':
      if speed > 0 and gear == 'drive':
        self.phase, self.left = 'swing', self.way.ahead
    elif self.phase == 'swing':
      if standing and self.left < THERE + .1 or standing and self.left < 1. and isinstance(back_from(pose, self.width, self.depth, self.car), Plan):
        self.phase = 'steer'
      elif self.left < -1.:
        return self._again()
    if self.phase == 'steer':
      if gear == 'reverse' and speed < 0:
        self.phase = 'back'
      else:
        way = back_from(pose, self.width, self.depth, self.car)
        if not isinstance(way, Plan):
          return self._again()
        self.way = way
    elif self.phase == 'back':
      v = pose.v * side
      if turn < LEVEL or self.way.curve * side < 0:
        self.phase = 'straighten'
      elif turn < ENDING and self.way.arc:  # so near to the end its radius would jump with every centimetre
        self.way.arc = turn / abs(self.way.curve)
      else:
        need = v / (1 - cos(turn))  # the radius that ends in the middle from here
        if need < self.car.radius / SPARE and self.car.radius * (1 - cos(turn)) - v > MISSED:
          return self._again()  # it does not fit any more: ahead and once more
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
      return {'phase': None, 'ended': self.ended, 'offers': self.offers[:6], 'reason': self.reason, 'keep': self.can_keep and self.car is not None}
    pose, way, car = self.pose, self.way, self.car
    if self.phase == 'kept':
      here = [round(pose.u, 3), round(pose.v, 3), round(pose.heading, 4)]
      rows = [[round(p.u, 2), round(p.v, 2), round(p.heading, 3)] for p in (*moves(pose, way, 6), *path(begin(pose, way), way, 10))] if way else []
      return {'phase': 'kept', 'ended': None, 'pose': here, 'start': [*here[:2], self.side * 1.571], 'way': rows, 'ahead': [], 'kept': True,
              'width': self.width, 'depth': self.depth, 'row': [], 'base': car.base, 'angle': round(self.angle), 'target': 0, 'full': False,
              'steady': True, 'left': self.better, 'swing': 0., 'close': False, 'zones': zones, 'crooked': False, 'hint': self.hint,
              'driven': round(self.driven, 1)}
    target = car.wheel({'turn': way.bend, 'swing': way.bend, 'steer': way.curve, 'back': way.curve}.get(self.phase, 0.))
    target = max(-car.lock, min(car.lock, target))
    left = {'forward': self.left, 'swing': self.left, 'back': way.arc, 'straight': way.last}.get(self.phase)
    ahead = {'forward': Plan(self.left, 0., 0., 0., 0., 0., way.bend, way.ahead), 'turn': Plan(0., 0., 0., 0., 0., 0., way.bend, way.ahead),
             'swing': Plan(0., 0., 0., 0., 0., 0., way.bend, max(0., self.left))}.get(self.phase)
    start = pose if ahead is None else begin(pose, ahead)
    stop = pose.drive(self.left, 0.) if self.phase == 'forward' else start  # of the move that is on now
    rows = [[round(p.u, 2), round(p.v, 2), round(p.heading, 3)] for p in path(start, way, 10)]
    close = zones is not None and max(zones[:3] if self.phase in ('turn', 'swing') or self.phase == 'forward' and self.left >= 0 else zones[3:]) == 3
    return {'phase': self.phase, 'ended': None, 'pose': [round(pose.u, 3), round(pose.v, 3), round(pose.heading, 4)], 'start': rows[0], 'way': rows,
            'stop': [round(stop.u, 2), round(stop.v, 2), round(stop.heading, 3)],
            'ahead': [[round(p.u, 2), round(p.v, 2), round(p.heading, 3)] for p in moves(pose, ahead, 8)] if ahead else [],
            'width': round(self.width, 2), 'depth': round(self.depth, 2), 'row': self.row[:12], 'base': car.base, 'angle': round(self.angle),
            'target': round(target), 'full': abs(target) > .85 * car.lock, 'steady': abs(self.angle - target) < STEADY,
            'left': None if left is None else round(left, 1), 'swing': round(way.swing, 1), 'close': close, 'zones': zones,
            'kept': self.kept, 'off': [round(pose.v * 100), round(degrees(pose.heading)), round((pose.u - stand(car, self.depth)) * 100)],
            'crooked': self.phase in ('straight', 'done') and (abs(pose.v) > .35 or abs(pose.heading) > radians(6))}


def side_of(pose):
  """Which way the space is from the driver's view before the turn."""
  return 'left' if 0 < pose.heading < pi else 'right'
