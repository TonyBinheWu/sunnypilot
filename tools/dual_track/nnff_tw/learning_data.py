"""Private EV6 research pairs. Only contemporaneous/reconstructed inputs reach the network."""
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from hashlib import sha256

import numpy as np

from ..log_report import events
from .metrics import phases
from .recording import MAX_ROWS, Capture, align
from .replay import match, reconstructed

# Columns 0:18 are network inputs. The remaining columns are labels and scoring metadata.
COMMAND, MOTION, CURRENT, PHASE, FRAME, RUN, WIDTH = range(18, 25)


@dataclass
class LearningCapture(Capture):
  outputs: list = field(default_factory=list)
  eligible: list = field(default_factory=list)

  def observe(self, stream):
    for e in stream:
      kind = e.which()
      if kind == 'carOutput':
        command = -e.carOutput.actuatorsOutput.torque
        self.outputs.append((e.logMonoTime, command if e.valid and abs(command) < .95 else np.nan))
        if len(self.outputs) > MAX_ROWS:
          raise ValueError('oversized output stream')
      elif kind == 'controlsState':
        lat = e.controlsState.lateralControlState
        ok = e.valid and lat.which() == 'torqueState'
        if ok:
          s = lat.torqueState
          ok = not s.saturated and str(s.nnffMode) in ('unknown', 'full') and abs(s.output) < .95
        self.eligible.append(ok)
      yield e


def labels(time, outputs):
  """Mean normalized controller output in [10, 30] ms. Includes feedback. No measured rack torque."""
  result = np.full(len(time), np.nan)
  if not outputs:
    return result
  ts, values = np.asarray(outputs).T
  if np.any(np.diff(ts) <= 0):
    raise ValueError('unordered carOutput')
  a = np.searchsorted(ts, time+10_000_000)
  b = np.searchsorted(ts, time+30_000_000, side='right')
  good = (b > a) & (b-a <= 4)
  finite = np.isfinite(values)
  count = np.r_[0, finite.cumsum()]
  good &= count[b]-count[a] == b-a
  sums = np.r_[0., np.where(finite, values, 0.).cumsum()]
  result[good] = (sums[b[good]]-sums[a[good]])/(b[good]-a[good])
  return result


def pairs(stream):
  rec = LearningCapture()
  rec.extract(rec.observe(stream))
  empty = np.empty((0, WIDTH))
  if (rec.delay is None or rec.gain != 1. or rec.counts['configured_on'] != 1 or not rec.rows or
      not rec.control or not rec.cars or not rec.outputs):
    return empty
  t, src, active, demand, actual, _, _, trace = np.asarray(rec.control, dtype=float).T
  model, exact = match(t, src, np.array([p[0] for p in rec.plans]))
  ok, v, _, longitudinal, _ = align(t, rec.cars, 30_000_000).T
  roll = align(t, rec.rolls, 120_000_000)[:, 0]
  ids = np.array([f.frame if f else -1 for f in rec.rows])
  eof = np.array([f.eof if f else 0 for f in rec.rows])
  yaw = np.array([f.yaw_rate if f and not f.blocked else np.nan for f in rec.rows])
  lateral = yaw*np.array([f.speed if f else np.nan for f in rec.rows])
  valid = (exact & rec.eligible & (active == 1) & (ok == 1) & ((trace < 0) | (trace == ids[model]))
           & np.isfinite([roll, demand, actual, lateral[model]]).all(axis=0))
  first = np.full(len(ids), -1)
  frames, pos = np.unique(model[exact], return_index=True)
  first[frames] = np.flatnonzero(exact)[pos]
  first[~valid[first]] = -1
  phase, _ = phases(eof, ids, yaw, first >= 0)

  # Keep all input-ready rows, even when no future label exists. A missing target
  # must not reset causal filtering. Bad cycles split the input history.
  dt = np.diff(eof)
  broken = (np.diff(ids) != 1) | (dt < 25_000_000) | (dt > 80_000_000) | (first[:-1] < 0) | (first[1:] < 0)
  breaks = np.cumsum(~valid | np.r_[True, np.diff(t) > 30_000_000])
  broken |= breaks[first[1:]] != breaks[first[:-1]]
  runs = np.r_[0, broken.cumsum()]
  j = np.arange(7, len(ids))
  keep = np.zeros(len(ids), bool)
  keep[j] = (runs[j-7] == runs[j]) & (first[j] >= 30) & (first[j]-29 >= first[j-7])
  idx, x, _ = reconstructed(rec, first, valid, t, v, longitudinal, roll, demand, actual, keep)
  cycle = first[idx]
  command = labels(t[cycle], rec.outputs)
  target = np.full(len(ids), np.nan)
  j = np.arange(len(ids)-6)
  paired = (runs[j] == runs[j+6]) & (np.abs(eof[j+6]-eof[j]-300_000_000) <= 25_000_000)
  target[j[paired]] = lateral[j[paired]+6]
  return np.column_stack((x, command, target[idx], lateral[idx], phase[idx], ids[idx], runs[idx]))


def segment_pairs(path):
  return pairs(events(path))


def collect(folder, workers):
  # Standard route--segment.zst names. Never split consecutive segments of a trip.
  segments = {}
  for path in folder.glob('*.zst'):
    key, _, number = path.stem.rpartition('--')
    if not key or not number.isdecimal() or (key, int(number)) in segments:
      raise ValueError('expected unique route--segment.zst names')
    segments[key, int(number)] = path
  if not segments or not 1 <= workers <= 8:
    raise ValueError('no segments or invalid worker count')
  keys = sorted(segments)
  groups = {}
  seen = set()
  with ProcessPoolExecutor(workers) as pool:
    samples = pool.map(segment_pairs, (segments[key] for key in keys))
    for i, ((trip, _), rows) in enumerate(zip(keys, samples, strict=True)):
      if len(rows):
        fingerprint = sha256(rows[:, :18].tobytes()).digest()
        if fingerprint in seen:
          raise ValueError('duplicate input segment')
        seen.add(fingerprint)
      rows[:, RUN] += i*MAX_ROWS
      groups.setdefault(trip, []).append(rows)
  return [np.concatenate(group) for group in groups.values()]
