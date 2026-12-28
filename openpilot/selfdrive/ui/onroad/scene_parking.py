"""Painted parking spaces from the road cameras at low speed, for the 3D scene of the device and the cockpit app. Display only.

A space needs two parallel lines at the width of a car, joined by a crossing line. It is remembered where it is on the ground, so it stays
while the car rolls past it and does not flash when one picture misses it.
The paint of all pictures is put together on the ground first. Nothing here tells whether a space may be used.
"""
from dataclasses import dataclass
import json
from math import atan2, cos, exp, hypot, pi, radians, sin
import os
from pathlib import Path

import numpy as np

PACKET = Path('/dev/shm/driving-scene-parking.json')
SLOW = 20 / 3.6          # m/s, faster than this nothing is looked for
FORGET = 32 / 3.6
STEP = .04               # m of one cell of the ground picture
AHEAD, SIDE = (1.6, 12.4), 8.
REACH = {'road': 12.2, 'wide': 9.}  # m, further away a line is less than two pixels wide
WIDTH = (2.05, 3.2)      # m between the lines
DEPTH = (4.2, 6.8)
OPEN_DEPTH = 5.3         # m drawn where the far end is out of the picture
BEHIND = 7.              # m behind the camera in which spaces are still looked for
GRID, CELLS = .05, 720   # m and cells of the ground that is put together
KEPT, RANGE = 90., 17.   # s and m that a space is remembered
PACKET_AGE = 4.          # s
EVERY = .35              # s between two pictures
STILL = 10               # pictures at a stop
GLIDE = .3


def ground_picture(grey, inverse, height, lens):
  """The road from above, and which cells the camera sees. grey: the full picture, a line across the road is thin. Row: forward, column: right."""
  import cv2
  rows, columns = round((AHEAD[1] - AHEAD[0]) / STEP), round(2 * SIDE / STEP)
  h, w = grey.shape
  # cell (column, row, 1) to (forward, right, down)
  cell = np.array([[0., STEP, AHEAD[0]], [STEP, 0., -SIDE], [0., 0., height]])
  to_image = np.linalg.inv(inverse) @ cell
  flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
  top = cv2.warpPerspective(grey, to_image, (columns, rows), flags=flags)
  inside = np.zeros((h, w), np.uint8)
  inside[2:int(h * .985), 2:w - 2] = 255
  seen = cv2.warpPerspective(inside, to_image, (columns, rows), flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) > 0
  seen[round((REACH.get(lens, AHEAD[1]) - AHEAD[0]) / STEP):] = False
  if lens == 'wide':  # its edges are bent
    column, row = np.meshgrid(np.arange(columns), np.arange(rows))
    seen &= np.abs(np.arctan2(column * STEP - SIDE, row * STEP + AHEAD[0])) < radians(48)
  return top, seen


def painted(top, seen):
  """Narrow bright lines. Areas and the wide bars of a crossing are left out."""
  import cv2
  kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (11, 11))
  smooth = cv2.GaussianBlur(top, (5, 5), 0)
  ridge = cv2.morphologyEx(smooth, cv2.MORPH_TOPHAT, kernel)
  solid = cv2.erode(seen.astype(np.uint8), np.ones((7, 7), np.uint8)) > 0
  if np.count_nonzero(solid) < 4000:
    return None
  values = ridge[solid]
  limit = max(12., float(values.mean() + 1.8 * values.std()))
  return ((ridge >= limit) & solid).astype(np.uint8) * 255


@dataclass
class Line:
  angle: float   # 0 to pi, from forward to the right
  offset: float  # across the line
  low: float     # along the line
  high: float

  def point(self, along):
    c, s = cos(self.angle), sin(self.angle)
    return along * c - self.offset * s, along * s + self.offset * c


def between(a, b):
  """Angle between two lines, 0 to 90 degrees."""
  d = abs(a - b) % pi
  return min(d, pi - d)


def aligned(a, b):
  """b counted in the direction of a."""
  if abs(a.angle - b.angle) <= pi / 2:
    return b
  return Line(b.angle + (pi if a.angle > b.angle else -pi), -b.offset, -b.high, -b.low)


def lines_of(mask):
  import cv2
  found = cv2.HoughLinesP(mask, 1, pi / 180, 22, minLineLength=round(.8 / STEP), maxLineGap=round(.35 / STEP))
  if found is None:
    return []
  parts = []
  for u0, v0, u1, v1 in found.reshape(-1, 4)[:400]:
    p, q = (v0 * STEP - BEHIND, u0 * STEP - SIDE), (v1 * STEP - BEHIND, u1 * STEP - SIDE)
    angle = atan2(q[1] - p[1], q[0] - p[0]) % pi
    parts.append((hypot(q[0] - p[0], q[1] - p[1]), angle, p, q))
  parts.sort(reverse=True, key=lambda part: part[0])
  lines = []
  for _, angle, p, q in parts:
    for line in lines:
      if between(line.angle, angle) > radians(5):
        continue
      c, s = cos(line.angle), sin(line.angle)
      across = [-s * x + c * y - line.offset for x, y in (p, q)]
      if max(map(abs, across)) > .16:
        continue
      along = sorted(c * x + s * y for x, y in (p, q))
      if along[0] > line.high + .7 or along[1] < line.low - .7:
        continue
      line.low, line.high = min(line.low, along[0]), max(line.high, along[1])
      break
    else:
      c, s = cos(angle), sin(angle)
      along = sorted(c * x + s * y for x, y in (p, q))
      lines.append(Line(angle, (-s * (p[0] + q[0]) + c * (p[1] + q[1])) / 2, *along))
  v, u = np.nonzero(mask)
  points = np.c_[v * STEP - BEHIND, u * STEP - SIDE]
  fitted = []
  for line in sorted(lines, key=lambda line: line.low - line.high):
    better = refit(line, points)
    if better is not None and not any(between(o.angle, better.angle) < radians(8) and same_place(o, better) for o in fitted):
      fitted.append(better)
  return fitted[:60]


def same_place(a, b):
  c, s = cos(a.angle), sin(a.angle)
  ends = [b.point(b.low), b.point(b.high)]
  along = sorted(c * x + s * y for x, y in ends)
  return max(abs(-s * x + c * y - a.offset) for x, y in ends) < .3 and along[0] < a.high + .3 and along[1] > a.low - .3


def refit(line, points):
  """Direction and ends from the painted cells themselves."""
  for reach in (.24, .13):
    c, s = cos(line.angle), sin(line.angle)
    along, across = points @ (c, s), points @ (-s, c) - line.offset
    near = (np.abs(across) < reach) & (along > line.low - 1.) & (along < line.high + 1.)
    if np.count_nonzero(near) < 20:
      return None
    along, across = along[near], across[near]
    middle = along.mean()
    slope = float(((along - middle) * across).sum() / max(1e-6, ((along - middle) ** 2).sum()))
    if abs(slope) > .15:
      return None
    foot = line.offset + across.mean() - slope * middle  # across = foot + slope * along
    angle = line.angle + float(np.arctan(slope))
    line = Line(angle, float(foot * cos(np.arctan(slope))), line.low, line.high)
  steps = np.sort(along)
  breaks = np.flatnonzero(np.diff(steps) > .45)
  runs = zip(np.r_[0, breaks + 1], np.r_[breaks, len(steps) - 1], strict=True)
  low, high = max(((steps[a], steps[b]) for a, b in runs), key=lambda run: run[1] - run[0])
  return Line(line.angle % pi if 0 <= line.angle < pi else line.angle, line.offset, float(low), float(high)) if high - low >= .9 else None


def looks_beyond(seen, line, along, direction):
  """Whether the picture shows the ground just past this end: only then the line ends there."""
  for step in (.35, .7):
    x, y = line.point(along + direction * step)
    row, column = round((x + BEHIND) / STEP), round((y + SIDE) / STEP)
    if not (0 <= row < seen.shape[0] and 0 <= column < seen.shape[1] and seen[row, column]):
      return False
  return True


def crossing(lines, a, b, ends):
  """A line that joins both side lines at these ends."""
  p, q = a.point(ends[0]), b.point(ends[1])
  gap = hypot(q[0] - p[0], q[1] - p[1])
  for line in lines:
    if between(line.angle, a.angle) < radians(50):
      continue
    c, s = cos(line.angle), sin(line.angle)
    if max(abs(-s * x + c * y - line.offset) for x, y in (p, q)) > .45:
      continue
    first, last = sorted(c * x + s * y for x, y in (p, q))
    if min(last, line.high) - max(first, line.low) >= .75 * gap:
      return True
  return False


def bar(line, a, b):
  """Where a line lies along a, if it goes from a to b and no further."""
  c, s = cos(a.angle), sin(a.angle)
  if between(line.angle, a.angle) < radians(70):
    return None
  ends = [line.point(line.low), line.point(line.high)]
  across = sorted(-s * x + c * y - a.offset for x, y in ends)
  gap = -s * b.point(0.)[0] + c * b.point(0.)[1] - a.offset
  low, high = sorted((0., gap))
  if abs(across[0] - low) > .4 or abs(across[1] - high) > .4:
    return None
  along = sum(c * x + s * y for x, y in ends) / 2
  return along if max(a.low, b.low) - .4 < along < min(a.high, b.high) + .4 else None


def roadside(lines):
  """One behind the other: two long lines with bars between them."""
  result = []
  for i, a in enumerate(lines):
    for b in lines[i + 1:]:
      if between(a.angle, b.angle) > radians(5):
        continue
      other, b = b, aligned(a, b)
      if not 1.8 <= abs(b.offset - a.offset) <= 2.9 or min(a.high, b.high) - max(a.low, b.low) < 3.:
        continue
      bars = sorted(at for line in lines if line is not a and line is not other and (at := bar(line, a, b)) is not None)
      for low, high in zip(bars, bars[1:], strict=False):
        if DEPTH[0] <= high - low <= DEPTH[1]:
          result.append([a.point(low), a.point(high), b.point(high), b.point(low)])
  return result


def rows_without_end(lines):
  """Side by side across our way, only the near ends are in the picture: three lines in even steps that start in a row."""
  result = []
  for a in lines:
    if between(a.angle, 0.) < radians(50) or a.high - a.low < 1.4:
      continue
    row = sorted((a if b is a else aligned(a, b) for b in lines if between(a.angle, b.angle) < radians(6) and b.high - b.low >= 1.4),
                 key=lambda b: b.offset)
    for name, away in (('low', 1), ('high', -1)):
      for first, second, third in zip(row, row[1:], row[2:], strict=False):
        steps = second.offset - first.offset, third.offset - second.offset
        if first is not a or not all(WIDTH[0] <= step <= WIDTH[1] for step in steps) or abs(steps[0] - steps[1]) > .3:
          continue
        starts = [getattr(line, name) for line in (first, second, third)]
        # They start beside us and lead away, evenly, also where the row is slanted
        side = first.point(starts[0])[1]
        if abs(starts[0] - 2 * starts[1] + starts[2]) > .5 or side * (first.point(starts[0] + away)[1] - side) <= 0 or abs(side) < 1.:
          continue
        for one, two, at, to in ((first, second, *starts[:2]), (second, third, *starts[1:])):
          result.append([one.point(at), one.point(at + away * OPEN_DEPTH), two.point(to + away * OPEN_DEPTH), two.point(to)])
  return result


def spaces(lines, seen):
  """Four corners (forward, right) of every space, in order around it."""
  result = []
  for i, a in enumerate(lines):
    for b in lines[i + 1:]:
      if between(a.angle, b.angle) > radians(6):
        continue
      b = aligned(a, b)
      # Compare where both are seen
      low, high = max(a.low, b.low), min(a.high, b.high)
      if high - low < 1.6:
        continue
      middle = (low + high) / 2
      p, q = a.point(middle), b.point(middle)
      s, c = sin(a.angle), cos(a.angle)
      gap = abs(-s * (q[0] - p[0]) + c * (q[1] - p[1]))
      if not WIDTH[0] <= gap <= WIDTH[1]:
        continue
      along_road = between(a.angle, 0.) < radians(30)
      closed_low, closed_high = crossing(lines, a, b, (a.low, b.low)), crossing(lines, a, b, (a.high, b.high))
      if not (closed_low or closed_high):
        # A line that runs on past the crossing line: use the place where they meet
        continue
      length = high - low
      if closed_low and closed_high:
        if not DEPTH[0] - .4 <= length <= DEPTH[1]:
          continue
      else:
        open_end = 'high' if closed_low else 'low'
        direction = 1 if closed_low else -1
        ends = getattr(a, open_end), getattr(b, open_end)
        finished = all(looks_beyond(seen, line, end, direction) for line, end in zip((a, b), ends, strict=True))
        if along_road and not (finished and DEPTH[0] <= length <= DEPTH[1] and gap <= 2.9):
          continue  # two lane lines at a stop line look alike
        if finished and not 3.6 <= length <= DEPTH[1]:
          continue
        if not finished:
          length = min(max(length, OPEN_DEPTH), DEPTH[1])
        # A slanted row: each line starts where it meets the crossing line
        if closed_low:
          result.append([a.point(a.low), a.point(a.low + length), b.point(b.low + length), b.point(b.low)])
        else:
          result.append([a.point(a.high - length), a.point(a.high), b.point(b.high), b.point(b.high - length)])
        continue
      result.append([a.point(low), a.point(high), b.point(high), b.point(low)])
  result += roadside(lines) + rows_without_end(lines)
  # Found twice
  kept = []
  for corners in result:
    center = np.mean(corners, axis=0)
    if all(hypot(*(center - np.mean(other, axis=0))) > 1.2 for other in kept):
      kept.append(corners)
  return kept[:12]


def find_spaces(mask, seen):
  """In the paint put together around the car. Row: from BEHIND forward, column: right."""
  if np.count_nonzero(mask) < 60:
    return []
  lines = lines_of(mask)
  return spaces(lines, seen) if 3 <= len(lines) else []


@dataclass
class Space:
  number: int
  corners: np.ndarray  # on the ground, in the frame of the start
  seen: float
  hits: int = 1
  misses: int = 0


class ParkingMap:
  """Where the painted spaces are, carried along with our own motion."""
  def __init__(self):
    self.reset()

  def reset(self):
    self.place, self.yaw = np.zeros(2), 0.
    self.spaces, self.last, self.number, self.motion = [], None, 0, (0., 0.)
    self.origin = np.zeros(2)  # of the middle of the grid
    self.paint = np.zeros((CELLS, CELLS), np.float32)
    self.views = np.zeros((CELLS, CELLS), np.float32)

  def move(self, now, speed, rate):
    """speed: m/s, negative in reverse. rate: rad/s to the right."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 5. or abs(speed) > FORGET:
      self.reset()
      dt = 0.
    before, self.motion, self.last = self.motion, (speed, rate), now
    turn = (before[1] + rate) / 2 * dt
    travel = (before[0] + speed) / 2 * dt
    self.place = self.place + travel * np.array([cos(self.yaw + turn / 2), sin(self.yaw + turn / 2)])
    self.yaw += turn
    self.spaces = [o for o in self.spaces if now - o.seen < KEPT and hypot(*(o.corners.mean(axis=0) - self.place)) < RANGE]

  def _turn(self):
    c, s = cos(self.yaw), sin(self.yaw)
    return np.array([[c, -s], [s, c]])

  def _cells(self, forward, step):
    """From (column, row, 1) of a picture around the car, starting at forward, to the grid."""
    c, s = cos(self.yaw), sin(self.yaw)
    ground = np.array([[c, -s, self.place[0]], [s, c, self.place[1]], [0., 0., 1.]])
    picture = np.array([[0., step, forward], [step, 0., -SIDE], [0., 0., 1.]])
    grid = np.array([[0., 1 / GRID, CELLS / 2 - self.origin[1] / GRID], [1 / GRID, 0., CELLS / 2 - self.origin[0] / GRID], [0., 0., 1.]])
    return grid @ ground @ picture

  def put(self, mask, seen):
    """One picture onto the ground. A cell counts as paint once most pictures show it."""
    import cv2
    shift = np.round((self.place - self.origin) / GRID).astype(int)
    if np.abs(shift).max() > 6 / GRID:
      move = np.array([[1., 0., -shift[1]], [0., 1., -shift[0]]])
      self.paint, self.views = (cv2.warpAffine(g, move, (CELLS, CELLS), flags=cv2.INTER_NEAREST) for g in (self.paint, self.views))
      self.origin = self.origin + shift * GRID
    to_grid = self._cells(AHEAD[0], STEP)
    size = CELLS, CELLS
    fresh = cv2.warpPerspective(mask, to_grid, size, flags=cv2.INTER_LINEAR) > 110
    where = cv2.warpPerspective(seen.astype(np.uint8), to_grid, size, flags=cv2.INTER_NEAREST) > 0
    self.views[where] += 1
    self.paint[where] += (fresh[where] - self.paint[where]) / np.minimum(self.views[where], 5.)

  def around(self):
    """The paint and the seen ground around the car as it stands now."""
    import cv2
    size = round(2 * SIDE / STEP), round((BEHIND + AHEAD[1]) / STEP)
    flags = cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP
    to_grid = self._cells(-BEHIND, STEP)
    paint = cv2.warpPerspective(np.where(self.views >= 2, self.paint, 0.).astype(np.float32), to_grid, size, flags=flags)
    seen = cv2.warpPerspective(self.views, to_grid, size, flags=cv2.INTER_NEAREST | cv2.WARP_INVERSE_MAP) >= 2
    return (paint > .42).astype(np.uint8) * 255, seen

  def add(self, found, seen, now):
    ground = self._turn()
    fresh = [np.asarray(corners) @ ground.T + self.place for corners in found]
    matched = set()
    for corners in fresh:
      center = corners.mean(axis=0)
      near = min(((hypot(*(o.corners.mean(axis=0) - center)), i) for i, o in enumerate(self.spaces) if i not in matched), default=(9., -1))
      if near[0] < 1.2:
        o = self.spaces[near[1]]
        # The corners may be counted from another end
        order = min((np.roll(corners[::way], k, axis=0) for k in range(4) for way in (1, -1)),
                    key=lambda c, o=o: np.abs(c - o.corners).sum())
        o.corners = o.corners + (order - o.corners) / min(o.hits + 1, 6)
        o.hits, o.misses, o.seen = o.hits + 1, 0, now
        matched.add(near[1])
      else:
        self.number = self.number % 9999 + 1
        self.spaces.append(Space(self.number, corners, now))
        matched.add(len(self.spaces) - 1)
    for i, o in enumerate(self.spaces):
      if i not in matched and self._in_view(o, seen):
        o.misses += 1
    self.spaces = [o for o in self.spaces if o.misses < (2 if o.hits < 2 else min(12, 4 + o.hits))]

  def _in_view(self, o, seen):
    local = (o.corners - self.place) @ self._turn()
    row = np.round((local[:, 0] + BEHIND) / STEP).astype(int)
    column = np.round((local[:, 1] + SIDE) / STEP).astype(int)
    inside = (row >= 0) & (row < seen.shape[0]) & (column >= 0) & (column < seen.shape[1])
    return bool(inside.all() and seen[row, column].all())

  def rows(self):
    """[number, four corners from the camera] of the spaces found in two pictures."""
    turn = self._turn()
    return [[o.number, np.round((o.corners - self.place) @ turn, 2).tolist()] for o in self.spaces if o.hits > 1]


class ParkingWatch:
  """Runs inside the process that already looks at the pictures."""
  def __init__(self, path=PACKET):
    self.map, self.path, self.active, self.published = ParkingMap(), path, False, 0.
    self.next, self.still = 0., 0

  def tick(self, sm, now):
    car, pose = sm['carState'], sm['livePose']
    usable = (sm.valid['carState'] and sm.alive['carState'] and car.canValid and not car.canTimeout
              and sm.valid['livePose'] and sm.alive['livePose'] and pose.angularVelocityDevice.valid)
    if not usable:
      self.active = False
      return
    speed = -car.vEgo if car.gearShifter == 'reverse' else car.vEgo
    self.map.move(now, speed, pose.angularVelocityDevice.z)
    self.active = abs(speed) <= SLOW
    if self.map.spaces or now - self.published < 1.:
      self.publish(now)

  def picture(self, buf, inverse, height, lens, now):
    """While the camera still holds the picture. At a stop a few of them are enough."""
    self.still = 0 if abs(self.map.motion[0]) > .1 else self.still
    if not self.active or inverse is None or now < self.next or self.still >= STILL:
      return None
    self.next, self.still = now + EVERY, self.still + 1
    grey = np.frombuffer(buf.data, dtype=np.uint8, count=buf.height * buf.stride).reshape(buf.height, buf.stride)[:, :buf.width]
    return ground_picture(grey, inverse, height, lens)

  def observe(self, picture, stamp, now):
    """picture: from picture(), taken at stamp."""
    if not self.active or picture is None:
      return
    top, seen = picture
    mask = painted(top, seen)
    if mask is None:
      return
    # The picture is a little older than the position
    age = min(.5, max(0., now - stamp))
    speed, rate = self.map.motion
    place, yaw = self.map.place, self.map.yaw
    self.map.yaw = yaw - rate * age
    self.map.place = place - speed * age * np.array([cos(yaw), sin(yaw)])
    self.map.put(mask, seen)
    self.map.place, self.map.yaw = place, yaw
    self.map.add(find_spaces(*(around := self.map.around())), around[1], now)
    if self.map.spaces:
      self.publish(now)

  def publish(self, now):
    rows = self.map.rows()
    if rows:
      self.published = now
    temporary = self.path.with_suffix('.tmp')
    try:
      temporary.write_text(json.dumps({'stamp': now, 'spaces': rows}))
      os.replace(temporary, self.path)
    except OSError:
      pass  # display only


def moved(corners, travel, turn):
  """Points from the camera after we drove on. turn: rad to the left."""
  c, s = cos(turn), sin(turn)
  return [((x - travel) * c - y * s, y * c + (x - travel) * s) for x, y in corners]


class ParkingSpaces:
  """What a screen shows: moves with every frame and glides to each correction."""
  def __init__(self, path=PACKET):
    self.path, self.shown, self.last, self.stamp, self.next, self.packet_at = path, {}, None, None, 0., 0.

  def update(self, now, speed, turn):
    """speed: m/s, negative in reverse. turn: rad/s to the left. Returns {number: corners} from the camera."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 1.5 or abs(speed) > FORGET:
      self.shown, dt = {}, 0.
    self.last = now
    for row in self.shown.values():
      row['target'], row['corners'] = moved(row['target'], speed * dt, turn * dt), moved(row['corners'], speed * dt, turn * dt)
    if now >= self.next:
      self.next = now + .1
      self._read(now, speed, turn)
    k = 1 - exp(-dt / GLIDE)
    for number, row in list(self.shown.items()):
      row['corners'] = [(a + (c - a) * k, b + (d - b) * k) for (a, b), (c, d) in zip(row['corners'], row['target'], strict=True)]
      if now - self.packet_at > PACKET_AGE:
        del self.shown[number]
    return {number: row['corners'] for number, row in self.shown.items()}

  def _read(self, now, speed, turn):
    try:
      packet = json.loads(self.path.read_bytes())
      stamp, rows = float(packet['stamp']), packet['spaces']
      age = now - stamp
      if stamp == self.stamp or not 0 <= age < PACKET_AGE:
        return
      found = {}
      for number, corners in rows[:24]:
        points = [(float(x), float(y)) for x, y in corners]
        if len(points) == 4 and all(abs(v) < 40 for p in points for v in p):
          found[int(number)] = moved(points, speed * age, turn * age)
    except (OSError, ValueError, KeyError, TypeError):
      return
    self.stamp, self.packet_at = stamp, stamp
    self.shown = {number: {'target': corners, 'corners': self.shown.get(number, {}).get('corners', corners)} for number, corners in found.items()}


def inside(corners, x, y):
  result = False
  for (a, b), (c, d) in zip(corners, corners[1:] + corners[:1], strict=True):
    if (b > y) != (d > y) and x < (c - a) * (y - b) / (d - b) + a:
      result = not result
  return result


def occupied(corners, vehicles):
  """vehicles: (forward to the near end, right). True once one of them is recognized in the space."""
  corners = list(corners)
  return any(inside(corners, x + deeper, y) for x, y in vehicles for deeper in (.4, 1.2, 2.2))


def nearest_free(spaces, taken):
  """The number of the closest space in which no vehicle was recognized, within 12 m."""
  best = min(((hypot(sum(x for x, _ in c) / 4, sum(y for _, y in c) / 4), n) for n, c in spaces.items() if n not in taken), default=(99., None))
  return best[1] if best[0] < 12. else None
