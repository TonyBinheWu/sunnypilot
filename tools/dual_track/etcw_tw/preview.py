"""Offline shadow estimates, in metres. No actuator outputs, model selection or control hooks."""
from collections import deque
from dataclasses import dataclass
from math import copysign, isfinite

from .recording import Frame, Track


def bound(value, limit):
  return max(-limit, min(limit, value))


@dataclass(frozen=True, slots=True)
class Estimate:
  lateral_16m: float | None
  lead_gap_1s: float | None
  crossing: tuple[int, ...]
  # Additional short transits that an endpoint-only estimator cannot represent.
  transits: tuple[tuple[int, float, float], ...]
  eligible: bool


def contiguous(a: Frame, b: Frame):
  return b.frame == a.frame+1 and 25_000_000 <= b.eof-a.eof <= 80_000_000


def lane_eligible(f: Frame):
  return (not f.blocked and 5 <= f.speed < 45 and abs(f.yaw_rate) < .23 and
          .75 <= f.confidence <= 1 and 0 <= f.uncertainty <= .26 and 2.7 <= f.right-f.left <= 4.15 and
          abs(f.path-(f.left+f.right)*.5) < .55 and abs(f.path) < 3.5)


def continuous_track(a: Track, b: Track, dt: float):
  return (a.key == b.key and abs(b.distance-a.distance-.5*(a.speed+b.speed)*dt) < .75
          and abs(a.lateral-b.lateral) < .55 and abs(a.speed-b.speed) < 2.0)


def travel(speed, acceleration):
  # Extrapolate a short observation only to standstill, never through it into reverse.
  v = max(speed, 0.)
  dt = min(1., -v/acceleration) if acceleration < 0 else 1.
  return dt * (v + .5*dt*acceleration)


class Preview:
  """One forward pass per segment. History is bounded, discarded on discontinuity or takeover."""
  def __init__(self):
    self.prev = None
    self.lanes = deque(maxlen=3)
    self.history = {}

  def reset(self):
    self.prev = None
    self.history.clear()
    self.lanes.clear()

  def _lateral(self, f):
    if not lane_eligible(f):
      self.lanes.clear()
      return None
    offset = (f.left+f.right)*.5-f.path
    if self.lanes and (abs(self.lanes[-1][0]-f.path) > .18 or abs(self.lanes[-1][1]-offset) > .20):
      self.lanes.clear()
    self.lanes.append((f.path, offset))
    if len(self.lanes) < 3:
      return f.path
    (a, da), (b, db), (c, dc) = self.lanes
    # Suppress alternating innovations. Preserve the current sample on a smooth ramp.
    jitter = .24 * bound(2*b-a-c, .10)
    center = sorted((da, db, dc))[1]
    # Do not pull a straight path toward a noisy lane midpoint. Fade in with turn rate.
    turn = min(1., max(0., (abs(f.yaw_rate)-.008)/.024))
    bias = .12 * turn * center if min(da, db, dc)*max(da, db, dc) > 0 else 0.
    return c + bound(jitter+bias, .065)

  def _track(self, f, t):
    past = self.history.setdefault(t.key, deque(maxlen=8))
    if past:
      dt = (f.radar_time-past[-1][0])*1e-9
      if dt == 0 and t == past[-1][1]:
        return None, None
      if not .012 <= dt <= .11 or not continuous_track(past[-1][1], t, dt):
        past.clear()
    past.append((f.radar_time, t, f.speed))
    gap = max(0., t.distance+t.speed) if t.key == f.lead else None
    span = (f.radar_time-past[0][0])*1e-9
    first = past[0][1]
    if len(past) >= 5 and span >= .18 and gap is not None and f.speed <= 15 and t.distance <= 45:
      ego_acc = bound((f.speed-past[0][2])/span, 4.)
      other_acc = bound(ego_acc + (t.speed-first.speed)/span, 5.)
      # Relative speed quantization is amplified by the short observation window.
      gap = max(0., t.distance+travel(f.speed+t.speed, .55*other_acc)-travel(f.speed, .55*ego_acc))
    if not (1.45 <= abs(t.lateral) <= 3.8 and 3 <= t.distance <= 45 and abs(f.yaw_rate) < .12 and
            isfinite(t.lateral_rate)):
      return gap, None
    # Preserve the 1 s constant-rate baseline. A possible through-crossing has
    # a separate review window and cannot replace the endpoint estimate.
    if abs(t.lateral+t.lateral_rate) <= 1.25:
      return gap, ()
    side = copysign(1., t.lateral)
    inward = -side*t.lateral_rate
    if not (len(past) >= 3 and span >= .08 and abs(t.lateral)+1.25 < inward <= 8.):
      return gap, None
    a, b, c = (past[i][1] for i in (-3, -2, -1))
    if not (side*a.lateral > side*b.lateral > side*c.lateral and
            min(-side*a.lateral_rate, -side*b.lateral_rate) >= .5*inward):
      return gap, None
    enter, leave = (abs(t.lateral)-1.25)/inward, (abs(t.lateral)+1.25)/inward
    if t.distance+t.speed*enter <= 1:
      return gap, None
    return gap, (enter, leave)

  def observe(self, f: Frame | None) -> Estimate:
    if (f is None or f.blocked or not 0 <= f.speed < 75 or not isfinite(f.yaw_rate) or f.eof <= 0 or
        not 0 <= f.age_ms < 150 or not 0 < f.execution_ms < 150):
      self.reset()
      return Estimate(None, None, (), (), False)
    if self.prev is not None and not contiguous(self.prev, f):
      duplicate = f.frame <= self.prev.frame or f.eof <= self.prev.eof
      self.reset()
      if duplicate:
        return Estimate(None, None, (), (), False)
    self.prev = f
    lateral = self._lateral(f)
    crossing, transits, lead_gap = [], [], None
    ids = {t.key for t in f.tracks}
    radar_age_ms = (f.eof - f.radar_time)*1e-6 + f.age_ms
    if (f.radar_time <= 0 or not 0 <= radar_age_ms < 150 or
        len(ids) != len(f.tracks) or len(ids) > 385):
      self.history.clear()
    else:
      for key in self.history.keys()-ids:
        del self.history[key]
      for t in f.tracks:
        if not (t.key >= 0 and 0 < t.distance <= 90 and abs(t.lateral) <= 8 and abs(t.speed) <= 70):
          self.history.pop(t.key, None)
          continue
        gap, enters = self._track(f, t)
        if gap is not None:
          lead_gap = gap
        if enters == ():
          crossing.append(t.key)
        elif enters is not None:
          transits.append((t.key, *enters))
    return Estimate(lateral, lead_gap, tuple(crossing), tuple(transits), len(self.lanes) == 3)
