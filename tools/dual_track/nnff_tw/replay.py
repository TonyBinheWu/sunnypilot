"""Paired offline replay. Model timestamps select controls, never the nearest video or a future service."""
from math import isfinite

import numpy as np

from openpilot.selfdrive.modeld.constants import ModelConstants
from ..etcw_tw.evaluation import displacement
from ..etcw_tw.preview import Preview
from ..log_report import events
from .metrics import Stats, phases, roads, steering
from .network import forward, sensitivity
from .recording import Capture, align


def match(times, sources, plans):
  """Return indices and admission mask. Never carry over a different model frame."""
  if not len(plans) or np.any(np.diff(plans) <= 0) or np.any(np.diff(times) <= 0):
    raise ValueError('empty or unordered clock')
  idx = np.minimum(np.searchsorted(plans, sources), len(plans)-1)
  return idx, (sources == plans[idx]) & (sources > 0) & (sources <= times) & (times-sources < 100_000_000)


def reconstructed(rec, indices, valid, time, speed, longitudinal, roll, demand, actual, selected):
  # In this EV6 profile useSteeringAngle zeroes jerk. Reconstruct the 30-cycle
  # deque after append, and the 4 future samples, with pitch assumed zero.
  complete = np.zeros(len(valid), bool)
  if len(valid) >= 30:
    gaps = ~valid | np.r_[True, np.diff(time) > 30_000_000]
    last_bad = np.maximum.accumulate(np.where(gaps, np.arange(len(valid)), -1))
    complete = np.arange(len(valid))-last_bad >= 30
  frames = np.flatnonzero((indices >= 0) & selected & complete[indices])
  inputs, offsets, keep = [], [], []
  for frame in frames:
    i = indices[frame]
    v, plan = speed[i], rec.plans[frame][1]
    if not 5 <= v < 45 or plan is None:
      continue
    ts = (np.array([.3, .6, 1., 1.5])+rec.delay+.2)*(1+.5*longitudinal[i]/v)
    if ts[0] <= 0:
      continue
    accel, bank, pitch = (np.interp(ts, ModelConstants.T_IDXS, arr) for arr in plan)
    past = [i-29, i-19, i-9]
    scale = np.interp(v, [0, 10, 20, 30], [15, 13, 10, 5])
    friction = (demand[i]-actual[i])*(1+(scale/v)**2)
    x = [v, demand[i], friction, roll[i], *demand[past], *accel, *roll[past], *((roll[i]+bank)*np.cos(pitch))]
    if np.isfinite(x).all():
      inputs.append(x)
      offsets.append(ts)
      keep.append(frame)
  return np.array(keep, dtype=int), np.array(inputs).reshape(-1, 18), np.array(offsets).reshape(-1, 4)


def joint(stats, rec, indices, valid, time, speed, longitudinal, roll, demand, actual, pid_f, path, tw, phase, reference):
  keep, inputs, offsets = reconstructed(rec, indices, valid, time, speed, longitudinal, roll, demand, actual, np.isfinite(tw))
  if not len(keep):
    return
  paired, base, variant = sensitivity(inputs, path[keep], tw[keep], offsets)
  selected = keep[paired]
  stats.counts['reconstructed'] += len(keep)
  stats.counts['joint_pairs'] += len(selected)
  if isfinite(rec.gain) and rec.gain > 0:
    stats.add('joint.abs_baseline_vs_logged_f', abs(rec.gain*base-pid_f[indices[selected]]))
  for label, mask in groups(phase[selected]):
    group = selected[mask]
    stats.add(label+'.joint_etcw_cm', 100*abs(path[group]-reference[group]))
    stats.add(label+'.joint_tw_cm', 100*abs(tw[group]-reference[group]))
    stats.add(label+'.abs_delta_ff', abs(variant[mask]-base[mask]))
    stats.add(label+'.abs_base_ff', abs(base[mask]))
    stats.add(label+'.abs_preview_ff', abs(variant[mask]))


def groups(phase):
  yield 'all', np.ones(len(phase), bool)
  for i, name in enumerate(('entry', 'middle', 'exit'), 1):
    yield name, phase == i


def score(rec):
  stats = Stats(rec.counts.copy())
  stats.counts.update(segments=1, model_frames=len(rec.rows), control_messages=len(rec.control))
  stats.add('stage_ms', rec.timing)
  if rec.delay is None:
    stats.counts['missing_profile'] += 1
    return stats
  if not rec.control or not rec.rows or not rec.cars:
    stats.counts['empty_segment'] += 1
    return stats

  time, src, active, demand, actual, output, pid_f, traced = np.array(rec.control, dtype=float).T
  model, exact = match(time, src, np.array([p[0] for p in rec.plans]))
  car_ok, speed, angle, longitudinal, eps = align(time, rec.cars, 30_000_000).T
  roll = align(time, rec.rolls, 120_000_000)[:, 0]
  ids = np.array([f.frame if f else -1 for f in rec.rows])
  eof = np.array([f.eof if f else 0 for f in rec.rows])
  yaw = np.array([f.yaw_rate if f and not f.blocked else np.nan for f in rec.rows])
  path = np.array([f.path if f else np.nan for f in rec.rows])
  unique = np.r_[True, (np.diff(ids) > 0) & (np.diff(eof) > 0)]
  observed = (traced >= 0) & exact & unique[model] & (ids[model] == traced)
  stats.counts['observed_full_matched'] += int(observed.sum())
  sample_ids = [i for i in rec.samples if observed[i]]
  if sample_ids:
    samples = np.array([rec.samples[i][0] for i in sample_ids])
    logged = np.array([rec.samples[i][1] for i in sample_ids])
    stats.add('trace.abs_ff_replay_error', abs(forward(samples)-logged))

  valid = (exact & unique[model] & ((traced < 0) | observed) & (active == 1) & (car_ok == 1)
           & np.isfinite([roll, demand, actual, pid_f, output, yaw[model]]).all(axis=0))
  stats.counts['qualified_controls'] += int(valid.sum())
  stats.counts['matched_controls'] += int(exact.sum())
  error = abs(demand-actual)
  steering(stats, time, valid, speed, yaw[model], angle, demand, actual, output, eps)
  roads(stats, time, valid, speed, roll, error, output, rec.vertical)

  # The first linked control is the representative for a model frame. Do not
  # skip ahead within a frame to find an enabled cycle after a disengagement.
  first = np.full(len(ids), -1)
  owned, pos = np.unique(model[exact], return_index=True)
  first[owned] = np.flatnonzero(exact)[pos]
  first[~valid[first]] = -1
  # Invalidate the whole interval if even one linked control was blocked.
  first[model[exact & ~valid]] = -1
  eligible = first >= 0
  phase, turns = phases(eof, ids, yaw, eligible)
  stats.counts['complete_curves'] += turns
  rows = [f if ok else None for f, ok in zip(rec.rows, eligible, strict=True)]
  preview = Preview()
  tw = np.full(len(rows), np.nan)
  reference = np.full(len(rows), np.nan)
  for j, frame in enumerate(rows):
    # Qualification may depend on later controls. It may filter the score,
    # but must never affect the causal ETCW preview history.
    estimate = preview.observe(rec.rows[j])
    if frame is not None and estimate.eligible and estimate.lateral_16m is not None and isfinite(path[j]):
      tw[j] = estimate.lateral_16m
      value = displacement(rows, j)
      if value is not None:
        reference[j] = value
  for label, mask in groups(phase):
    subset = mask & eligible
    stats.add(label+'.accel_error', error[first[subset]])
    paired = subset & np.isfinite(reference)
    for name, prediction in [('etcw', path), ('tw', tw)]:
      stats.add(label+'.'+name+'_cm', 100*abs(prediction[paired]-reference[paired]))
    stats.add(label+'.signed_mae_delta_cm', 100*(abs(tw[paired]-reference[paired])-abs(path[paired]-reference[paired])))
  # Equal-weight per-curve check. Only compare complete curves with paired
  # displacement labels in all three phases, not three disjoint populations.
  starts = np.flatnonzero((phase == 1) & np.r_[True, phase[:-1] == 0])
  ends = np.flatnonzero((phase == 3) & np.r_[phase[1:] == 0, True]) + 1
  for start, end in zip(starts, ends, strict=True):
    region = np.arange(start, end)
    kept = region[np.isfinite(reference[region])]
    if len(np.unique(phase[kept])) == 3:
      delta = 100*(abs(tw[kept]-reference[kept]) - abs(path[kept]-reference[kept]))
      stats.add('curve.delta_cm', delta.mean())
      stats.add('curve.etcw_cm', 100*abs(path[kept]-reference[kept]).mean())
      stats.add('curve.tw_cm', 100*abs(tw[kept]-reference[kept]).mean())
      stats.add('curve.pairs', len(kept))
      stats.add('curve.speed_kph', speed[first[kept]].mean()*3.6)
      for j, name in enumerate(('entry', 'middle', 'exit'), 1):
        stats.add(f'curve.{name}_delta_cm', delta[phase[kept] == j].mean())
      stats.counts['curve_better'] += int(delta.mean() < 0)
      stats.counts['curve_worse'] += int(delta.mean() > 0)
  # Require the same independent displacement label for the network comparison.
  tw[~np.isfinite(reference)] = np.nan
  # For future traced recordings also run the same experiment on real network
  # inputs, separate from the reconstruction. At most one sample per model.
  chosen = {}
  for i in sample_ids:
    if valid[i] and np.isfinite(tw[model[i]]):
      chosen.setdefault(model[i], i)
  if chosen:
    slots = np.array(list(chosen))
    cycles = np.array(list(chosen.values()))
    inputs = np.array([rec.samples[i][0] for i in cycles])
    ok = (inputs[:, 0] >= 5) & (inputs[:, 0] < 45) & (abs(inputs[:, 0]-speed[cycles]) < .5)
    times = (np.array([.3, .6, 1., 1.5])+rec.delay+.2)*(1+.5*longitudinal[cycles[ok]]/inputs[ok, 0])[:, None]
    _, baseline, changed = sensitivity(inputs[ok], path[slots[ok]], tw[slots[ok]], times)
    stats.add('trace.abs_delta_ff', abs(changed-baseline))
  joint(stats, rec, first, valid, time, speed, longitudinal, roll, demand, actual, pid_f, path, tw, phase, reference)
  return stats


def segment(path):
  return score(Capture().extract(events(path)))
