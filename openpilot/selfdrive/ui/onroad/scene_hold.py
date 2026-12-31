"""Keeps what the camera recognized on the screen until the next picture has been examined. Display only.

With the small driving model the C4 has time for one picture in about 1.5 s, the two lenses take turns, and a result only counts for .65 s.
Shown as they come, vehicles flash. Here each one moves on with its own estimated speed over ground and ours, and is corrected or dropped by
the next picture that covers its place. Only rows without a radar target pass here, a measured one is never held.
"""
from dataclasses import dataclass
from math import atan2, cos, exp, hypot, radians, sin

from openpilot.selfdrive.ui.onroad.scene_motion import compatible_kind

HOLD = 3.8             # s after the last picture that showed it: one lens comes round every 3 s
CONFIRMED_HOLD = 5.0   # s, recognized in two pictures
FRESH = .65            # s, as long as a result counts without this
STILL_SHOWN = -3.0     # m from the camera, further back it has passed
RANGE = 65.
VIEW = {'road': (radians(24), 5.), 'wide': (radians(42), 3.)}  # half the angle and the distance that a lens surely covers
WIDE_RANGE = 25.       # m, the wide lens overlooks smaller things beyond
GLIDE = .4             # s in which a correction is made on the screen
OWN_LANE, ROADSIDE = 1.8, 4.8  # m
FASTEST = 40.          # m/s
FLOWS = (10., 15.)     # m/s of ours from which nobody parks in the lane beside us any more
# m/s that the first guess is off for a vehicle, on a fast road, for a person. Half of ours is added where it may stand
DRIVES, FLOWING, SURE = 5., 3., 3.
CHANGES = 2.           # m/s², its speed may change


@dataclass
class Held:
  number: int
  kind: str
  d: float
  y: float
  v: float              # over ground, along our direction
  heading: float | None
  seen: float
  place: float          # time of the last picture
  p: float              # m over ground at that time, from all pictures
  spread: tuple         # variance of p, of both and of v
  hits: int = 1
  misses: int = 0
  off_d: float = 0.     # what the screen still has to catch up
  off_y: float = 0.


def first_speed(kind, y, v_ego, heading=None):
  """Until other pictures tell: in our lane it moves with us, at the roadside it stands, between them half the error either way.

  On a fast road the lane beside us moves as well. With half of our speed a vehicle that keeps pace with us would run past on the screen.
  """
  if kind == 'person' or abs(y) > ROADSIDE:
    return 0.
  if abs(y) < OWN_LANE:
    return v_ego
  flows = max(0., min(1., (v_ego - FLOWS[0]) / (FLOWS[1] - FLOWS[0])))
  if heading is not None and cos(heading) < -.7:
    return -v_ego * flows  # it faces us
  return v_ego * (1 + flows) / 2


def blur(d):
  """Variance of an estimated distance. A single camera tells the direction well and the distance badly."""
  return (.5 + .08 * abs(d)) ** 2


def first_spread(kind, y, v_ego, d):
  flows = max(0., min(1., (v_ego - FLOWS[0]) / (FLOWS[1] - FLOWS[0])))
  doubt = SURE if kind == 'person' else DRIVES + flows * (FLOWING - DRIVES)
  if kind != 'person' and abs(y) >= OWN_LANE:
    doubt += v_ego / 2 * (1 - flows if abs(y) <= ROADSIDE else 1.)
  return blur(d), 0., doubt ** 2


def corrected(p, v, spread, measured, noise, gone):
  """Place and speed over ground after another picture. Two pictures shortly after each other tell little about the speed."""
  pp, pv, vv = spread
  drift = (CHANGES * gone) ** 2
  pp, pv, vv = pp + 2 * gone * pv + gone * gone * vv, pv + gone * vv, vv + drift
  a, b = pp / (pp + noise), pv / (pp + noise)
  off = measured - p - v * gone
  return p + v * gone + a * off, max(-FASTEST, min(FASTEST, v + b * off)), ((1 - a) * pp, (1 - a) * pv, vv - b * pv)


def covered(lens, d, y):
  angle, near = VIEW.get(lens, (0., 0.))
  return d > near and abs(atan2(y, d)) < angle and (lens != 'wide' or d < WIDE_RANGE)


class SceneHold:
  def __init__(self):
    self.reset()

  def reset(self):
    self.held, self.last, self.exposure, self.number, self.travelled = [], None, None, 0, 0.

  def _move(self, dt, v_ego, turn):
    """turn: rad/s to the left."""
    self.travelled += v_ego * dt
    c, s = cos(turn * dt), sin(turn * dt)
    for o in self.held:
      d = o.d + (o.v - v_ego) * dt
      o.d, o.y = d * c - o.y * s, o.y * c + d * s
      fade = exp(-dt / GLIDE)
      o.off_d, o.off_y = o.off_d * fade, o.off_y * fade

  def _picture(self, rows, exposure, age, lenses, v_ego, turn):
    c, s = cos(turn * age), sin(turn * age)

    def now(d, y, v):
      """The rows are as old as the picture."""
      d += (v - v_ego) * age
      return d * c - y * s, y * c + d * s

    pairs = []
    for i, o in enumerate(self.held):
      for j, (kind, d, y, *_) in enumerate(rows):
        if compatible_kind(o.kind, kind):
          a, b = now(d, y, o.v)
          pairs.append((hypot((a - o.d) / (2.7 + .14 * d), (b - o.y) / (1. + .03 * d)), i, j))
    pairs.sort()
    taken, used = {}, set()
    for miss, i, j in pairs:
      if miss < 1.6 and i not in taken and j not in used:
        taken[i] = j
        used.add(j)
    kept = []
    for i, o in enumerate(self.held):
      if i not in taken:
        o.misses += any(covered(lens, o.d, o.y) for lens in lenses)
        if o.misses < (2 if o.hits > 1 else 1):
          kept.append(o)
        continue
      kind, d, y, *extra = rows[taken[i]]
      ours = self.travelled - v_ego * age
      o.p, o.v, o.spread = corrected(o.p, o.v, o.spread, d + ours, blur(d), exposure - o.place)
      shown_d, shown_y = o.d + o.off_d, o.y + o.off_y
      o.kind, o.heading = kind, extra[0] if extra else None
      o.d, o.y = now(o.p - ours, y, o.v)
      o.off_d, o.off_y = shown_d - o.d, shown_y - o.y
      o.seen, o.place, o.hits, o.misses = exposure, exposure, o.hits + 1, 0
      kept.append(o)
    for j, (kind, d, y, *extra) in enumerate(rows):
      if j not in used:
        self.number = self.number % 9999 + 1
        heading = extra[0] if extra else None
        v = first_speed(kind, y, v_ego, heading)
        kept.append(Held(self.number, kind, *now(d, y, v), v, heading, exposure, exposure, d + self.travelled - v_ego * age,
                         first_spread(kind, y, v_ego, d)))
    self.held = kept

  def update(self, rows, exposure, lenses, v_ego, turn, now, measured=()):
    """Rows (kind, forward and right of the camera, heading) for now. exposure: when the picture of rows was taken, None without a valid one.
    measured: (forward, right) from the radar. An estimate gives way to it, so that no vehicle is drawn twice."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 1.5:
      self.reset()
      dt = 0.
    self.last = now
    self._move(dt, v_ego, turn)
    if exposure is not None and 0 <= now - exposure < 1.5 and (self.exposure is None or exposure > self.exposure):
      self.exposure = exposure
      self._picture(rows, exposure, now - exposure, lenses, v_ego, turn)
    self.held = [o for o in self.held if now - o.seen < (CONFIRMED_HOLD if o.hits > 1 else HOLD) and STILL_SHOWN < o.d < RANGE and abs(o.y) < 18]
    return tuple((o.kind, o.d + o.off_d, o.y + o.off_y, o.heading) for o in self.held if now - o.seen < FRESH or not any(
      abs(o.d - d) < 3 + .15 * o.d and abs(o.y - y) < 1.8 for d, y in measured))
