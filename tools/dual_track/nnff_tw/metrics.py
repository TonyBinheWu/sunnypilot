"""Offline metrics. No inference of cause from a steering or accelerometer trace."""
from array import array
from collections import Counter
from dataclasses import dataclass, field

import numpy as np


@dataclass
class Stats:
  counts: Counter = field(default_factory=Counter)
  values: dict = field(default_factory=dict)

  def add(self, key, values):
    x = np.asarray(values, dtype='d').reshape(-1)
    if not np.isfinite(x).all():
      raise ValueError('invalid metric '+key)
    if len(x):
      self.values.setdefault(key, array('d')).frombytes(x.tobytes())

  def merge(self, other):
    self.counts.update(other.counts)
    for key, xs in other.values.items():
      self.values.setdefault(key, array('d')).extend(xs)

  def report(self):
    metrics = {}
    for key, xs in sorted(self.values.items()):
      x = np.frombuffer(xs, dtype='d')
      metrics[key] = {'n': len(x), 'mean': float(x.mean()), 'median': float(np.median(x)), 'p95': float(np.percentile(x, 95))}
    return {'counts': dict(sorted(self.counts.items())), 'metrics': metrics}


def runs(mask, times, gap):
  """Half-open intervals. Gaps and clock errors break the interval even if still eligible."""
  dt = np.diff(times)
  linked = mask[:-1] & mask[1:] & (dt > 0) & (dt <= gap)
  return zip(np.flatnonzero(mask & ~np.r_[False, linked]), np.flatnonzero(mask & ~np.r_[linked, False])+1, strict=True)


def reversals(angle, excursion):
  # Confirm each reversal only after the full excursion from a running extremum.
  lo = hi = angle[0]
  direction = count = 0
  for x in angle[1:]:
    lo, hi = min(x, lo), max(x, hi)
    if direction != 1 and x-lo >= excursion:
      count += int(direction == -1)
      direction, hi = 1, x
    elif direction != -1 and hi-x >= excursion:
      count += int(direction == 1)
      direction, lo = -1, x
  return count


def phases(times, ids, yaw, active):
  """Only complete same-sign turns bounded by low yaw on both sides. Split by elapsed time."""
  out = np.zeros(len(times), dtype=int)
  turns = 0
  for sign in (-1, 1):
    for a, b in runs(active & (sign*yaw > .012), times, 80_000_000):
      if not a or b == len(times) or not (active[a-1] and active[b]) or abs(yaw[a-1]) > .012 or abs(yaw[b]) > .012:
        continue
      dt = np.diff(times[a-1:b+1])
      if not (np.all(np.diff(ids[a-1:b+1]) == 1) and np.all((dt >= 25_000_000) & (dt <= 80_000_000))):
        continue
      span = times[b]-times[a]
      if span < 1_500_000_000 or max(sign*yaw[a:b]) < .03:
        continue
      out[a:b] = 1 + 3*(times[a:b]-times[a])//span
      turns += 1
  return out, turns


def steering(stats, times, valid, speed, yaw, angle, demand, actual, output, eps):
  straight = (speed >= 80/3.6) & (abs(yaw) <= .008) & (abs(actual) <= .25) & (abs(demand) <= .25)
  low = (speed >= 5/3.6) & (speed <= 30/3.6)
  for key, mask, threshold, duration in [('straight', straight, .3, 2.), ('slow', low, 1., 1.)]:
    for a, b in runs(valid & mask, times, 30_000_000):
      t = (times[a:b]-times[a])*1e-9
      if t[-1] < duration:
        continue
      x = angle[a:b]
      stats.counts[key+'_intervals'] += 1
      stats.counts[key+'_ns'] += int(times[b-1]-times[a])
      stats.counts[key+'_reversals'] += reversals(x, threshold)
      if key == 'slow':
        stats.add('slow.abs_command_step', abs(np.diff(output[a:b])))
        stats.add('slow.abs_command_per_s', abs(np.diff(output[a:b])/np.diff(t)))
        if np.isfinite(eps[a:b]).all():
          stats.add('slow.abs_eps_step', abs(np.diff(eps[a:b])))
      else:
        # Non-overlapping 2 s windows within each uninterrupted straight.
        start = 0
        while t[-1]-t[start] >= 2:
          stop = int(np.searchsorted(t, t[start]+2))
          u, y = t[start:stop], x[start:stop]
          residual = y - np.polyval(np.polyfit(u-u[0], y, 1), u-u[0])
          stats.add('straight.rms_deg', np.sqrt(np.mean(residual**2)))
          stats.add('straight.peak_to_peak_deg', np.ptp(residual))
          start = stop


def surface(z):
  residual = np.abs(z-np.mean(z))
  rms = np.sqrt(np.mean(residual**2))
  # Remove the largest 10% before deciding whether vibration is sustained.
  core = np.sort(residual)[:int(.9*len(z))]
  if np.sqrt(np.mean(core**2)) >= .50:
    return 'rough'
  if residual.max() >= 2.5:
    return 'impact'
  return 'quiet' if rms < .35 else 'other'


def roads(stats, times, valid, speed, roll, error, output, vertical):
  moving = valid & (speed >= 5)
  for key, mask in [('small_roll', abs(roll) < np.deg2rad(1)), ('large_roll', abs(roll) >= np.deg2rad(2))]:
    selected = moving & mask
    stats.add(key+'.accel_error', error[selected])
    stats.add(key+'.speed_kph', speed[selected]*3.6)
  if not vertical:
    return
  vt, z = np.array(vertical).T
  if np.any(np.diff(vt) <= 0):
    stats.counts['vertical_clock_rejected'] += 1
    return
  for a, b in runs(moving, times, 30_000_000):
    while times[b-1]-times[a] >= 1e9:
      end = times[a]+1e9
      c = np.searchsorted(times, end)
      left, right = np.searchsorted(vt, [times[a], end])
      values = z[left:right]
      if (80 <= len(values) <= 130 and np.isfinite(values).all()
          and np.max(np.diff(np.r_[times[a], vt[left:right], end])) <= 50_000_000):
        group = surface(values)
        stats.add(group+'.accel_error', np.mean(error[a:c]))
        stats.add(group+'.command_step', np.mean(abs(np.diff(output[a:c]))))
        stats.add(group+'.speed_kph', np.mean(speed[a:c])*3.6)
      a = c
