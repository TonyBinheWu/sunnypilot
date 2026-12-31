"""Vehicles and people of the 3D scene glide between two measurements and neither flash nor change their shape. Display only.

A radar target can be missing for some frames, change its number or its class. Here it fades in, stays for a moment without a measurement while
it moves on with its own speed, and fades out. Every sensor and every reflection of a vehicle reports it somewhere else: two bodies never
overlap, so whatever lies within the body of a vehicle that is shown belongs to it. A vehicle that another one hides is remembered: it drives
on over ground until we could see it again, and is dropped when nothing is there. So is one in the gap between the sensors beside us and one
behind us for a moment. One that comes back where it was expected is still the same, with its class. The cockpit app does the same in
carrot/web/src/features/cockpit/steady_tracks.js.
"""
from dataclasses import dataclass, field
from math import atan2, cos, exp, hypot, pi, sin

HOLD = .9           # s without a measurement
MEMORY, KNOWN = 3.5, 1.   # s that one is remembered behind another vehicle, s that it must have been measured before
BESIDE_GAP, GAP_SIDE, GAP_MEMORY, REAR_MEMORY = (-7., 11.), (1.3, 5.5), 2.5, 2.   # m, m and s beside us, s behind us
ASLEEP = 4.         # s that it is known without being shown
LOOK = .3           # s after the view is free again in which it has to be found
HALF, TAIL = .9, -4.7     # m half the width that hides something, m from the front bumper to our rear one
FADE_IN, FADE_OUT = .25, .35
FADE_DOUBLE = .12    # s
KIND = .8           # s that another class has to be reported more than this one
GLIDE, TURN = .24, .3
FLIP = 1.3         # rad, no vehicle turns this far between two pictures: its direction was a mistake and is replaced at once
AHEAD = .3          # s that a measurement is moved on
SURE = .2           # s that something further away has to exist before it is shown
CLOSE = 15.         # m, this near it is shown at once
QUIET, GOES = 1., 1.8   # m/s over ground: stands, moves. A distant position is less exact
SPAN = 1.                 # s that its way over ground is measured
RESTS, WENT = .6, .3      # s until it counts
LINES, LINE_RANGE = 2., 45.  # m/s from which its way is shown, m
AMBER_AFTER = 3.          # s ahead that a crossing vehicle is looked for
BODY = {'truck': 8.2, 'bus': 10.5, 'motorcycle': 2., 'bicycle': 2., 'person': .8}  # m from its near end that belong to it, otherwise CAR
CAR, WIDE = 4.4, 1.3      # m, half of the room it takes to the side
LANES, SIDEWAYS = 4.5, 1.8  # m to the side up to which cars drive one behind the other, m between cars that park side by side beyond
BESIDE, DOUBTED = 9., .6   # m from a vehicle in the same lane in which another has to exist for longer before it is shown, s
REPEATED = .15            # s
OTHER, ENDS, SETTLED = 1., .28, .8  # m that a measurement is off, s until it counts, s after which the speed is known
CLASH, NEARER = .2, .4    # s that two overlap before one goes, that a nearer end is seen before the vehicle is drawn there
BODIES, RIDERS = frozenset(('car', 'van', 'truck', 'bus')), frozenset(('motorcycle', 'bicycle', 'person'))


def alike(a, b):
  return a == b or {a, b} <= BODIES or {a, b} <= RIDERS


def room(kind, d):
  """How far apart along and across the road two things are at least that are not the same."""
  return BODY.get(kind, CAR), (WIDE if kind in BODIES else .7) + .008 * abs(d)


def inside(o, d, y, source='radar', *, part=1.):
  """Within the body of a vehicle that is measured at o.d: its near end ahead of us, about its middle behind us."""
  length, side = room(o.kind, d)
  if source == 'camera' and not o.ranged and min(abs(y), abs(o.y)) > LANES:
    length = min(length, SIDEWAYS)  # one picture tells them apart
  back = min(length, CAR)
  return -back * part < d - o.d < (length if o.d > 0 else back) * part and abs(y - o.y) < side


def explains(o, d, y):
  """A radar without a class and an estimate of the camera that nothing else explains: they disagree about the range."""
  return o.ranged and o.alone and abs(d - o.d) < 3. + .15 * abs(d) and abs(y - o.y) < 1.4 + .02 * abs(d)


def turned(angle):
  return atan2(sin(angle), cos(angle))


@dataclass
class Steady:
  kind: str
  d: float           # last measurement
  y: float
  at: float
  shown_d: float
  shown_y: float
  first: float
  seen: float
  heading: float | None = None
  wanted: float | None = None
  vd: float = 0.
  vy: float = 0.
  other: str | None = None
  doubt: float = 0.
  opacity: float = 0.
  ranged: bool = True  # its place comes from a radar
  alone: bool = False  # the camera has not found it in this picture
  classed: bool = True  # the camera or the radar has told what it is
  sure: float = SURE
  clash: float = 0.
  out: bool = False    # was a second picture of another one, fades out
  nearer: float = 0.
  other_end: float = 0.
  rest: float = 0.
  going: float = 0.
  went: bool = False
  still: float = 0.   # 0 to 1, it has stood since we came near
  mark: float = 0.    # 0 to 1, we brake for it or it crosses our way
  line: float = 0.    # m that its way is shown ahead of it
  way: float = 0.     # rad to the right, where it goes over ground
  until: float = 0.   # s without a measurement that it is still shown
  asleep: bool = False  # not shown any more, but known when it comes back
  pace: float | None = None  # our speed for which vd counts
  track: list = field(default_factory=list)  # (time, forward, right) over ground
  ours: tuple = (0., 0.)

  def expected(self, now):
    age = min(AHEAD, now - self.at)
    return self.d + self.vd * age, self.y + self.vy * age

  def over_ground(self, now, dt, speed, turn):
    """Forward and right in m/s from the way of about a second, None before that is known. turn: ours in rad/s to the left."""
    self.ours = self.ours[0] + (speed + turn * self.y) * dt, self.ours[1] - turn * (self.d + 3.) * dt
    if self.at == now or not self.track or now - self.track[-1][0] >= .25:
      self.track.append((now, self.d + self.ours[0], self.y + self.ours[1]))
    while now - self.track[0][0] > SPAN:
      self.track.pop(0)
    passed = self.track[-1][0] - self.track[0][0]
    if passed < SPAN / 2:
      return None
    n = max(1, len(self.track) // 3)
    (t0, x0, y0), (t1, x1, y1) = (tuple(sum(v) / n for v in zip(*rows, strict=True)) for rows in (self.track[:n], self.track[-n:]))
    return ((x1 - x0) / (t1 - t0), (y1 - y0) / (t1 - t0)) if t1 > t0 else None

  def remember(self, now, dt, gone, speed, turn):
    """Without a measurement it keeps its speed over ground, whatever we do meanwhile."""
    if speed is None:
      return
    if gone > 0 and self.pace is not None:
      self.vd += self.pace - speed
      self.d, self.y = self.d - turn * self.y * dt, self.y + turn * (self.d + 3.) * dt
      if gone > AHEAD:
        (self.d, self.y), self.at = self.expected(now), now
        if self.seen - self.first < SETTLED:
          self.vd = self.vy = 0.  # seen too briefly to know its speed: it must not run past us
    self.pace = speed

  def judge(self, now, dt, gone, speed, turn, path, cause):
    known = self.over_ground(now, dt, speed, turn) if gone <= 0 else None
    if gone > 0:
      self.track.clear()
    x, y = known or (0., 0.)
    pace, blur = hypot(x, y), .01 * abs(self.shown_d)
    at = path(self.shown_d) if path is not None else 0.
    if known is not None:
      self.going = self.going + dt if pace > GOES + blur else 0.
      self.went |= self.going >= WENT
      # Only while we move ourselves something parked differs from someone who waits at the light like us
      if pace > QUIET + blur:
        self.rest = 0.
      elif speed > 2.:
        self.rest += dt
    still = self.rest >= RESTS and not self.went and abs(self.shown_y - at) > 1.6 and self.kind in BODIES
    self.still += max(-dt / .4, min(dt / .4, float(still) - self.still))
    goes = self.went and pace > LINES and abs(self.shown_d) < LINE_RANGE and self.kind != 'person'
    if goes:
      self.way = self.heading if self.heading is not None else atan2(y, x) if abs(y) > .25 * abs(x) else 0. if x > 0 else pi
      goes = not (abs(self.shown_y - at) < 1.3 and abs(self.way) < .35)  # its way would lie on ours
    self.line += ((max(2.5, min(9., .8 * pace)) if goes else 0.) - self.line) * (1 - exp(-dt / .3))
    crosses = False
    if self.went and self.shown_d > 0 and abs(y) > 1. and self.kind != 'person':
      t = (at - self.shown_y) / y
      crosses = (0 <= t < AMBER_AFTER or abs(self.shown_y - at) < 1.5) and 0 < self.shown_d + x * max(0., t) < max(20., 3.5 * speed)
    caused = cause is not None and abs(self.shown_d - cause[0]) < 3. and abs(self.shown_y - cause[1]) < 1.5
    self.mark += max(-dt / .4, min(dt / .25, float(crosses or caused) - self.mark))


def hidden(o, others):
  """Whether one of the measured vehicles stands between it and us."""
  ahead = o.d > 0
  far = o.d if ahead else TAIL - o.d
  if far <= 2.:
    return False
  side = atan2(o.y, far)
  for p in others:
    near = p.d if ahead else TAIL - p.d
    if p is not o and p.kind in BODIES and 1. < near < far - 2. and abs(side - atan2(p.y, near)) < atan2(HALF, near):
      return True
  return False


def memory(o, others):
  """How long it is shown without a measurement, where nothing would tell that it has gone."""
  if hidden(o, others):
    return MEMORY
  if BESIDE_GAP[0] < o.d < BESIDE_GAP[1] and GAP_SIDE[0] < abs(o.y) < GAP_SIDE[1]:
    return GAP_MEMORY
  return REAR_MEMORY if o.d <= BESIDE_GAP[0] else 0.


class SteadyActors:
  def __init__(self):
    self.reset()

  def reset(self):
    self.held, self.shown, self.last = [], [], None

  @property
  def busy(self):
    """Something still moves on or fades without a new measurement."""
    return any((o.opacity < 1 or o.seen != self.last) and not o.asleep for o in self.held)

  @staticmethod
  def _kind(o, kind, passed, rider=False):
    """Pictures in which a car looks like a truck do not change it until they outweigh the others. rider: seen together with it."""
    if not o.classed:
      o.kind, o.classed = kind, True
    elif kind == 'person' and o.kind in ('motorcycle', 'bicycle') and (rider or o.went):
      pass  # who sits on it
    elif kind == o.kind:
      o.doubt = max(0., o.doubt - passed)
    else:
      o.doubt = o.doubt + passed if kind == o.other else passed
      o.other = kind
      if o.doubt >= (KIND / 2 if o.kind == 'person' else KIND):
        o.kind, o.doubt = kind, 0.

  def _take(self, o, kind, d, y, heading, source, now):
    if now - o.seen > AHEAD:  # found again: the step from where it was expected is no speed
      o.d, o.y, o.at = d, y, now
      o.track.clear()
    gone = now - o.at
    # Another reflection of the same vehicle, for a picture or two, does not make it jump
    away = abs(d - o.expected(now)[0]) > OTHER and now - o.first > SETTLED and gone < AHEAD and source != 'camera' and o.ranged
    o.other_end = o.other_end + min(.2, now - o.seen) if away else 0.
    if away and o.other_end < ENDS:
      pass
    elif away:
      o.d, o.y, o.at, o.other_end = d, y, now, 0.
      o.track.clear()
    elif (d, y) != (o.d, o.y) or gone > REPEATED and source != 'camera':  # a radar that repeats a place means it, the camera has no new picture
      if gone > .03:
        k = min(1., gone / .4)
        o.vd += k * (max(-45., min(45., (d - o.d) / gone)) - o.vd)
        o.vy += k * (max(-4., min(4., (y - o.y) / gone)) - o.vy)
        o.at = now
        o.d, o.y = d, y
      elif gone <= 0:
        o.d, o.y = d, y
    if source != 'radar':
      self._kind(o, kind, min(.2, now - o.seen))
    o.ranged, o.alone = source != 'camera', source == 'radar'
    o.seen = now
    if heading is not None:
      o.heading = heading if o.heading is None else o.heading
      o.wanted = heading

  def _absorb(self, rows, used, now, dt):
    """Give what lies within the body of a vehicle to it, and let one of two go that overlap."""
    present = [o for o in self.held if o.seen == now]
    order = sorted((j for j in range(len(rows)) if j not in used), key=lambda j: (rows[j][4] == 'camera', abs(rows[j][1])))
    nearer = set()
    for j in order:
      kind, d, y, heading, source = rows[j]
      best, least = None, 9.
      for o in present:
        if not (alike(o.kind, kind) or source == 'radar'):
          continue
        fits = inside(o, d, y, source) or source == 'camera' and explains(o, d, y)
        miss = abs(d - o.d) / 4 + abs(y - o.y)
        if fits and (best is None or miss < least):
          best, least = o, miss
      if best is None:
        continue
      used.add(j)
      if source == 'camera':
        best.alone = False
      if source != 'radar':
        self._kind(best, kind, dt, True)
        if best.heading is None and heading is not None:
          best.heading = best.wanted = heading
      if source != 'camera' and 0 < d < best.d - 1.:
        nearer.add(id(best))
        best.nearer += dt
        if best.nearer >= NEARER:  # its real end, glide there
          best.d, best.y, best.at, best.nearer = d, y, now, 0.
          best.track.clear()
    for o in present:
      if id(o) not in nearer:
        o.nearer = max(0., o.nearer - dt)
    clashing = set()
    for i, o in enumerate(present):
      for p in present[i + 1:]:
        if not alike(o.kind, p.kind):
          continue
        weak, strong = (o, p) if (o.ranged, -o.first) < (p.ranged, -p.first) else (p, o)
        if inside(strong, weak.d, weak.y, 'radar' if weak.ranged else 'camera', part=.95) or not weak.ranged and explains(strong, weak.d, weak.y):
          clashing.add(id(weak))
    for o in present:
      o.clash = o.clash + dt if id(o) in clashing else max(0., o.clash - dt)
      if o.clash >= CLASH:
        o.out = True

  def update(self, rows, now, speed=None, turn=0., path=None, cause=None):
    """rows: (kind, forward, right, heading, source), source: 'camera', 'radar' for a place without a class, 'both'.
    Returns them steady, with an opacity and the speed towards or away from us.
    With our own speed `held` also tells who stands, where the others go and whom we brake for: path(forward) is our way to the
    right, cause the (forward, right) of the vehicle we brake for."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 1.5:
      self.reset()
      dt = 0.
    self.last = now
    rows = [(*row[:4], row[4] if len(row) > 4 else 'both') for row in rows]
    pairs = []
    for i, o in enumerate(self.held):
      if o.out:
        continue
      a, b = o.expected(now)
      for j, (kind, d, y, _, source) in enumerate(rows):
        if alike(o.kind, kind) or source == 'radar':
          miss = hypot((d - a) / (2 + .1 * abs(d)), (y - b) / (1.1 + .02 * abs(d)))
          if miss < 1:  # the estimate of the camera does not move what a radar measures
            pairs.append((miss + (1. if source == 'camera' and o.ranged else 0.), i, j))
    taken, used = set(), set()
    for _, i, j in sorted(pairs):
      if i not in taken and j not in used:
        taken.add(i)
        used.add(j)
        self._take(self.held[i], *rows[j], now)
    # The same vehicle reported by another sensor, some way off: it takes the place of the one that was just lost
    lost = [(i, o) for i, o in enumerate(self.held) if i not in taken and (o.opacity > 0 or o.asleep) and not o.out]
    for j, row in enumerate(rows):
      if j in used:
        continue
      near = min(((hypot((row[1] - o.shown_d) / (4 + .1 * abs(row[1]) + 1.5 * max(0., now - o.seen - HOLD)), (row[2] - o.shown_y) / 2.), i) for i, o in lost
                  if i not in taken and (alike(o.kind, row[0]) or row[4] == 'radar')), default=(9., -1))
      if near[0] < 1:
        taken.add(near[1])
        used.add(j)
        o = self.held[near[1]]
        o.d, o.y, o.at = row[1], row[2], now  # glide there, this step is no speed
        if o.asleep:
          o.shown_d, o.shown_y = o.d, o.y
        o.track.clear()
        self._take(o, *row, now)
    self._absorb(rows, used, now, dt)
    # What is left is new. The nearest reflection first, the others of the same vehicle belong to it
    for j, (kind, d, y, heading, source) in sorted(enumerate(rows), key=lambda row: (row[1][4] == 'camera', abs(row[1][1]))):
      if j in used:
        continue
      same = next((o for o in self.held if o.first == now and (alike(o.kind, kind) or source == 'radar')
                   and (inside(o, d, y, source) or source == 'camera' and explains(o, d, y))), None)
      if same is not None:
        same.alone &= source != 'camera'
      else:
        doubted = any(o.opacity > 0 and not o.out and now - o.seen < HOLD and alike(o.kind, kind)
                      and abs(o.d - d) < BESIDE and abs(o.y - y) < 1.6 for o in self.held)
        self.held.append(Steady(kind, d, y, now, d, y, now, now, heading, ranged=source != 'camera', classed=source != 'radar', alone=source == 'radar',
                                sure=DOUBTED if doubted else SURE))
    present = [o for o in self.held if o.seen == now and not o.out]
    kept, glide, round_, result = [], 1 - exp(-dt / GLIDE), 1 - exp(-dt / TURN), []
    self.shown = []  # in the order of the result
    for o in self.held:
      gone = now - o.seen
      # Its successor under another class or number is there already
      if gone > 0 and not o.out and any(alike(o.kind, p.kind) and abs(o.shown_d - p.shown_d) < CAR and abs(o.shown_y - p.shown_y) < 1.6 for p in present):
        continue
      # A remembered one gives way to whatever was seen since
      if gone > HOLD and any(p is not o and p.opacity > 0 and p.seen > o.seen and alike(o.kind, p.kind)
                             and abs(o.shown_d - p.shown_d) < BODY.get(p.kind, CAR) + .6 and abs(o.shown_y - p.shown_y) < 1.6 for p in self.held):
        continue
      if gone <= 0:
        o.until, o.asleep = HOLD, False
      elif o.opacity > 0 and o.seen - o.first >= KNOWN:
        o.until = max(o.until, min(memory(o, present), gone + LOOK))
      hold = o.until or HOLD
      visible = gone < hold and not o.out and (o.seen - o.first >= o.sure or o.sure == SURE and abs(o.d) < CLOSE)
      if dt:
        o.opacity = min(1., o.opacity + dt / FADE_IN) if visible else max(0., o.opacity - dt / (FADE_DOUBLE if o.out else FADE_OUT))
      elif visible:
        o.opacity = 1.
      if (gone >= hold or o.out) and o.opacity <= 0:
        o.asleep = speed is not None and not o.out and gone < ASLEEP and o.seen - o.first >= KNOWN
        if not o.asleep:
          continue
      kept.append(o)
      o.remember(now, dt, gone, speed, turn)
      a, b = o.expected(now)
      o.shown_d += o.vd * dt
      o.shown_y += o.vy * dt
      o.shown_d += (a - o.shown_d) * glide
      o.shown_y += (b - o.shown_y) * glide
      wanted = o.wanted
      if wanted is not None and o.heading is not None:
        off = turned(wanted - o.heading)
        o.heading = turned(o.heading + (off if abs(off) > FLIP else off * round_))
      if o.opacity > 0:
        result.append((o.kind, o.shown_d, o.shown_y, o.heading, o.opacity, o.vd))
      if speed is not None:
        o.judge(now, dt, gone, speed, turn, path, cause)
      if o.opacity > 0:
        self.shown.append(o)
    self.held = kept
    return tuple(result)
