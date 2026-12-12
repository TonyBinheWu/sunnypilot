"""Paired offline comparisons. The only consumer of future observations is this scorer."""
from array import array
from collections import Counter, defaultdict
from math import cos, isfinite, sin
from time import perf_counter_ns

import numpy as np

from .preview import Preview, contiguous, continuous_track
from .recording import LOOKAHEAD


def displacement(rows, index):
  """Integrate measured forward speed and device yaw in the initial frame, up to 16 m."""
  x = y = angle = 0.
  a = rows[index]
  for k in range(index+1, min(index+81, len(rows))):
    b = rows[k]
    if b is None or b.blocked or not contiguous(a, b) or not isfinite(b.yaw_rate):
      break
    dt = (b.eof-a.eof)*1.e-9
    step = .5*(b.speed+a.speed)*dt
    da = .5*(b.yaw_rate+a.yaw_rate)*dt
    dx, dy = step*cos(angle+.5*da), step*sin(angle+.5*da)
    if x+dx >= LOOKAHEAD:
      return y + dy * (LOOKAHEAD-x)/dx
    x, y, angle, a = x+dx, y+dy, angle+da, b
  return None


def future_track(rows, maps, index, track, *, same_lead):
  """Same ID and continuous range across the horizon. Missing labels are never negatives."""
  f = rows[index]
  start, prev = f.radar_time, track
  entered = False
  for k in range(index+1, min(index+31, len(rows))):
    g = rows[k]
    if g is None or g.blocked or not contiguous(f, g) or (same_lead and g.lead != track.key):
      return None
    cur = maps[k].get(track.key)
    if cur is None:
      return None
    if g.radar_time == f.radar_time:
      if cur != prev:
        return None
    else:
      dt = (g.radar_time-f.radar_time)*1.e-9
      if not .012 <= dt <= .11 or not continuous_track(prev, cur, dt):
        return None
    if g.radar_time-start >= 1_000_000_000:
      weight = (start+1_000_000_000-f.radar_time)/(g.radar_time-f.radar_time)
      lateral = prev.lateral + (cur.lateral-prev.lateral)*weight
      return prev.distance + (cur.distance-prev.distance)*weight, lateral, entered or abs(lateral) <= 1.25
    entered |= abs(cur.lateral) <= 1.25
    prev, f = cur, g
  return None


def scores(counts):
  hit, miss, false = counts['tp'], counts['fn'], counts['fp']
  def ratio(n, d):
    return round(n/d, 5) if d else None
  return {**{k: counts[k] for k in ('tp','fp','tn','fn')}, 'precision': ratio(hit, hit+false),
          'recall': ratio(hit, hit+miss), 'f1': ratio(2*hit, 2*hit+false+miss)}


class Scorer:
  def __init__(self):
    self.counts = Counter()
    self.errors = defaultdict(lambda: [0, 0., 0.])
    self.cross = [Counter(), Counter()]
    self.swept = [Counter(), Counter()]
    self.counts.update(segments=0, model_frames=0, accepted=0, recorded_execution_over_35ms=0)
    self.timing = defaultdict(lambda: array('d'))

  def _add(self, k, old, new):
    row = self.errors[k]
    row[0] += 1
    row[1] += abs(old)
    row[2] += abs(new)

  def segment(self, samples):
    preview = Preview()
    rows, predictions, maps = [], [], []
    self.counts['segments'] += 1
    for f in samples:
      if len(rows) >= 20_000:
        raise ValueError('split into individual segments')
      rows.append(f)
      start = perf_counter_ns()
      out = preview.observe(f)
      cost = (perf_counter_ns()-start)*1e-6
      predictions.append(out)
      maps.append({t.key: t for t in f.tracks} if f else {})
      self.counts['model_frames'] += 1
      if f is not None and f.tracks and not f.blocked:
        self.counts['unblocked_frames_with_radar'] += 1
      if f is not None:
        self.counts['accepted'] += 1
        self.counts['recorded_raw_checked'] += int(f.decoded_raw)
        self.timing['recorded_execution_ms'].append(f.execution_ms)
        self.timing['recorded_eof_to_publish_ms'].append(f.age_ms)
        self.counts['recorded_execution_over_35ms'] += int(f.execution_ms > 35)
        if not f.blocked:
          self.timing['desktop_preview_ms'].append(cost)

    for i, (f, out) in enumerate(zip(rows, predictions, strict=True)):
      if f is None or f.blocked:
        continue
      if out.eligible:
        raw, adj, center = f.path, out.lateral_16m, .5*(f.left+f.right)
        self._add('lane_center_m', raw-center, adj-center)
        future = displacement(rows, i)
        if future is not None:
          self._add('future_path_m', raw-future, adj-future)
          if abs(f.yaw_rate) >= .025:
            self._add('curve_future_path_m', raw-future, adj-future)
          else:
            self._add('straight_future_path_m', raw-future, adj-future)
        a, b = rows[i-2], rows[i-1]
        if predictions[i-1].eligible and predictions[i-2].eligible:
          ratio = (f.eof-b.eof)/(b.eof-a.eof)
          self._add('jitter_m', raw-b.path-ratio*(b.path-a.path),
                    adj-predictions[i-1].lateral_16m-ratio*(predictions[i-1].lateral_16m-predictions[i-2].lateral_16m))
      if not f.radar_time or (i and rows[i-1] and rows[i-1].radar_time == f.radar_time):
        continue
      for t in f.tracks:
        if t.key == f.lead and out.lead_gap_1s is not None and f.speed <= 15 and t.distance <= 45:
          actual = future_track(rows, maps, i, t, same_lead=True)
          if actual is not None:
            base, tw = max(0., t.distance+t.speed)-actual[0], out.lead_gap_1s-actual[0]
            self._add('city_gap_m', base, tw)
            if f.speed + t.speed <= 2.:
              self._add('slow_lead_gap_m', base, tw)
        if not (1.45 <= abs(t.lateral) <= 3.8 and 3 <= t.distance <= 45 and abs(f.yaw_rate) < .12):
          continue
        actual = future_track(rows, maps, i, t, same_lead=False)
        if actual is None:
          continue
        label = abs(actual[1]) <= 1.25
        baseline = abs(t.lateral+t.lateral_rate) <= 1.25
        endpoint = t.key in out.crossing
        swept = endpoint or any(key == t.key for key, _, _ in out.transits)
        for pair, truth, estimate in ((self.cross, label, endpoint), (self.swept, actual[2], swept)):
          for counter, called in zip(pair, (baseline, estimate), strict=True):
            counter[('t' if called == truth else 'f')+('p' if called else 'n')] += 1

  def report(self):
    return {'counts': dict(self.counts),
            'mae': {k: {'n': n, 'baseline': round(b/n, 7), 'preview': round(p/n, 7)} for k,(n,b,p) in self.errors.items()},
            'one_second_corridor': {'constant_lateral_rate': scores(self.cross[0]), 'preview': scores(self.cross[1])},
            'during_one_second': {'endpoint_only': scores(self.swept[0]), 'with_transits': scores(self.swept[1])},
            'timing': {key: {f'p{p}': round(float(np.percentile(values, p)), 6) for p in (50,95,99)}
                       for key,values in self.timing.items() if values}}
