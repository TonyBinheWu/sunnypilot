"""Vehicles and people of the 3D scene glide between two measurements and neither flash nor change their shape. Display only.

A radar target can be missing for some frames, change its number or its class. Here it fades in, stays for a moment without a measurement while
it moves on with its own speed, and fades out. The same idea as carrot/web/src/features/cockpit/steady_tracks.js in the cockpit app.
"""
from dataclasses import dataclass
from math import atan2, cos, exp, hypot, sin

HOLD = .9           # s without a measurement
FADE_IN, FADE_OUT = .25, .35
KIND = .8           # s that another class has to be reported more than this one
GLIDE, TURN = .14, .3
AHEAD = .3          # s that a measurement is moved on
SURE = .2           # s that something further away has to exist before it is shown
CLOSE = 15.         # m, this near it is shown at once
BODIES, RIDERS = frozenset(('car', 'van', 'truck', 'bus')), frozenset(('motorcycle', 'bicycle', 'person'))


def alike(a, b):
  return a == b or {a, b} <= BODIES or {a, b} <= RIDERS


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

  def expected(self, now):
    age = min(AHEAD, now - self.at)
    return self.d + self.vd * age, self.y + self.vy * age


class SteadyActors:
  def __init__(self):
    self.reset()

  def reset(self):
    self.held, self.last = [], None

  @property
  def busy(self):
    """Something still moves on or fades without a new measurement."""
    return any(o.opacity < 1 or o.seen != self.last for o in self.held)

  def _take(self, o, kind, d, y, heading, now):
    if (d, y) != (o.d, o.y):
      gone = now - o.at
      if gone > .03:
        k = min(1., gone / .4)
        o.vd += k * (max(-45., min(45., (d - o.d) / gone)) - o.vd)
        o.vy += k * (max(-4., min(4., (y - o.y) / gone)) - o.vy)
        o.at = now
        o.d, o.y = d, y
      elif gone <= 0:
        o.d, o.y = d, y
    passed = min(.2, now - o.seen)
    if kind == o.kind:
      o.doubt = max(0., o.doubt - passed)
    else:
      o.doubt = o.doubt + passed if kind == o.other else passed
      o.other = kind
      if o.doubt >= KIND:
        o.kind, o.doubt = kind, 0.
    o.seen = now
    if heading is not None:
      o.heading = heading if o.heading is None else o.heading
      o.wanted = heading

  def update(self, rows, now):
    """rows: (kind, forward, right, heading). Returns them steady, with an opacity and the speed towards or away from us."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 1.5:
      self.reset()
      dt = 0.
    self.last = now
    pairs = []
    for i, o in enumerate(self.held):
      a, b = o.expected(now)
      for j, (kind, d, y, _) in enumerate(rows):
        if alike(o.kind, kind):
          miss = hypot((d - a) / (2 + .1 * abs(d)), (y - b) / (1.1 + .02 * abs(d)))
          if miss < 1:
            pairs.append((miss, i, j))
    taken, used = set(), set()
    for _, i, j in sorted(pairs):
      if i not in taken and j not in used:
        taken.add(i)
        used.add(j)
        self._take(self.held[i], *rows[j], now)
    # The same vehicle reported by another sensor, some way off: it takes the place of the one that was just lost
    lost = [(i, o) for i, o in enumerate(self.held) if i not in taken and o.opacity > 0]
    for j, row in enumerate(rows):
      if j in used:
        continue
      near = min(((hypot((row[1] - o.shown_d) / (4 + .1 * abs(row[1])), (row[2] - o.shown_y) / 2.), i) for i, o in lost
                  if i not in taken and alike(o.kind, row[0])), default=(9., -1))
      if near[0] < 1:
        taken.add(near[1])
        used.add(j)
        o = self.held[near[1]]
        o.d, o.y, o.at = row[1], row[2], now  # glide there, this step is no speed
        self._take(o, *row, now)
    for j, (kind, d, y, heading) in enumerate(rows):
      if j not in used:
        self.held.append(Steady(kind, d, y, now, d, y, now, now, heading))
    present = [o for o in self.held if o.seen == now]
    kept, glide, turn, result = [], 1 - exp(-dt / GLIDE), 1 - exp(-dt / TURN), []
    for o in self.held:
      gone = now - o.seen
      # Its successor under another class or number is there already
      if gone > 0 and any(alike(o.kind, p.kind) and abs(o.shown_d - p.shown_d) < 3 and abs(o.shown_y - p.shown_y) < 1.4 for p in present):
        continue
      visible = gone < HOLD and (o.seen - o.first >= SURE or abs(o.d) < CLOSE)
      if dt:
        o.opacity = min(1., o.opacity + dt / FADE_IN) if visible else max(0., o.opacity - dt / FADE_OUT)
      elif visible:
        o.opacity = 1.
      if gone >= HOLD and o.opacity <= 0:
        continue
      kept.append(o)
      a, b = o.expected(now)
      o.shown_d += o.vd * dt
      o.shown_y += o.vy * dt
      o.shown_d += (a - o.shown_d) * glide
      o.shown_y += (b - o.shown_y) * glide
      wanted = o.wanted
      if wanted is not None and o.heading is not None:
        o.heading = turned(o.heading + turned(wanted - o.heading) * turn)
      if o.opacity > 0:
        result.append((o.kind, o.shown_d, o.shown_y, o.heading, o.opacity, o.vd))
    self.held = kept
    return tuple(result)
