"""Display-only ground-plane velocity from consecutive camera observations and measured ego motion."""

from dataclasses import dataclass
import math


def compatible_kind(first, second):
  parents = ('car', 'truck', 'bus')
  return first == second or (first == 'van' and second in parents) or (second == 'van' and first in parents)


@dataclass
class Track:
  kind: str
  forward: float
  right: float
  vf: float = 0.0
  vr: float = 0.0
  count: int = 0
  samples: tuple[tuple[float, float, float], ...] = ()
  van_seen: float | None = None

  def motion_heading(self):
    # Fit the trajectory in the current car frame. Slow crossing pedestrians can
    # accumulate lateral evidence, even when no single per-frame delta is decisive.
    if len(self.samples) < 4:
      return None
    # Reacquire after a stop or turn once the most recent four samples alone
    # resolve the new direction. Long windows help a steadily walking person.
    direction = self.fit_heading(self.samples[-4:])
    if direction is not None or len(self.samples) == 4:
      return direction
    return self.fit_heading(self.samples)

  def fit_heading(self, samples):
    elapsed = samples[-1][0] - samples[0][0]
    if elapsed < 0.55:
      return None
    ts = [stamp - samples[0][0] for stamp, _, _ in samples]
    mean_t = sum(ts) / len(ts)
    offsets = [t - mean_t for t in ts]
    variance = sum(t * t for t in offsets)
    mean_f = sum(f for _, f, _ in samples) / len(ts)
    mean_r = sum(r for _, _, r in samples) / len(ts)
    vf = sum(t * (f - mean_f) for t, (_, f, _) in zip(offsets, samples, strict=True)) / variance
    vr = sum(t * (r - mean_r) for t, (_, _, r) in zip(offsets, samples, strict=True)) / variance
    speed = math.hypot(vf, vr)
    if speed < 0.55:
      return None
    # Bottom-of-box range is less certain than lateral position, increasingly so
    # at long range. Residuals include inconsistent ground contact and turns.
    spread = max(math.hypot(f - mean_f - vf * t, r - mean_r - vr * t) for t, (_, f, r) in zip(offsets, samples, strict=True))
    floor = (0.32 + 0.024 * self.forward) * abs(vf / speed) + (0.18 + 0.009 * self.forward) * abs(vr / speed)
    if elapsed * speed < 2 * floor + 3 * spread:
      return None
    dt = ts[-1] - ts[-2]
    _, prev_f, prev_r = samples[-2]
    if ((self.forward - prev_f) * vf + (self.right - prev_r) * vr) < 0.2 * dt * speed**2:
      return None
    return math.atan2(vr, vf)


class SceneMotion:
  def __init__(self):
    self.tracks = []
    self.stamp = self.ego = None

  def update(self, detections, stamp, ego, pending_bodies=()):
    tracks = [Track(kind, f, r, samples=((stamp, f, r),), van_seen=stamp if kind == 'van' else None) for kind, f, r in detections]
    dt = stamp - self.stamp if self.stamp is not None else 0.0
    valid = ego is not None and all(math.isfinite(v) for v in ego) and 0 <= ego[0] < 65 and abs(ego[1]) < 1.5
    if valid and self.ego is not None and 0.08 <= dt <= 0.85:
      speed, rate = [(a + b) * 0.5 for a, b in zip(self.ego, ego, strict=True)]
      yaw, travel = rate * dt, speed * dt
      c, s = math.cos(yaw), math.sin(yaw)
      df, dr = (s / rate * speed, (1 - c) / rate * speed) if abs(rate) > 0.0001 else (travel, 0.0)

      def in_current_frame(f, r):
        return c * (f - df) + s * (r - dr), -s * (f - df) + c * (r - dr)

      predictions = []
      candidates = []
      for i, old in enumerate(self.tracks):
        f, r = in_current_frame(old.forward, old.right)
        vf, vr = c * old.vf + s * old.vr, -s * old.vf + c * old.vr
        predictions.append((f, r, vf, vr))
        for j, new in enumerate(tracks):
          if not compatible_kind(new.kind, old.kind):
            continue
          lateral = abs(new.right - r - vr * dt)
          distance = math.hypot(new.forward - f - vf * dt, lateral)
          limit = (8 if old.count else 32) * dt + 0.5 + 0.015 * new.forward
          if distance <= limit and lateral <= min(limit, 18 * dt + 1):
            candidates.append((distance, i, j))
      # A crowded or crossing pair with two equally plausible matches gets no heading.
      assigned, consumed = set(), set()
      for distance, i, j in sorted(candidates):
        if i in assigned or j in consumed or any((a == i or b == j) and (a, b) != (i, j) and d < distance + 1.0 for d, a, b in candidates):
          continue
        assigned.add(i)
        consumed.add(j)
        old, new = self.tracks[i], tracks[j]
        # Only the scheduling gap can carry a recent body label. Require a close,
        # unique track association; position and motion still use this frame.
        if (j in pending_bodies and old.kind == 'van' and old.van_seen is not None
            and stamp - old.van_seen <= .55 and distance < .45 + .012 * new.forward):
          new.kind, new.van_seen = 'van', old.van_seen
        f, r, vf, vr = predictions[i]
        measured = ((new.forward - f) / dt, (new.right - r) / dt)
        consistent = math.hypot(measured[0] - vf, measured[1] - vr) < 2.5 + 0.04 * new.forward
        if consistent or not old.count:
          history = tuple((t, *in_current_frame(f, r)) for t, f, r in old.samples[-7:] if stamp - t <= 2.65)
          new.samples = history + new.samples
        new.count = old.count + 1 if consistent else 1
        new.vf, new.vr = ((0.5 * v + 0.5 * m) if consistent else m for v, m in zip((vf, vr), measured, strict=True))
    self.tracks, self.stamp, self.ego = tracks, stamp, ego if valid else None
    return [(t.kind, t.forward, t.right, t.motion_heading()) for t in tracks]
