"""Offline comparison of manually reviewed Taiwan traffic windows. No vehicle outputs."""
import argparse
from bisect import bisect_left
from collections import defaultdict
from functools import partial
import json
from pathlib import Path

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, _offroad
from ..full_view import dimensions, events, pairs, verify
from .full_view import WARMUP, artifact, periphery, side_view, stream, window

SCENES = ('junction', 'scooter', 'oncoming')
SPLITS = ('development', 'validation')
COUNT = 40


VIEWS = {'stock': None, 'full': periphery, 'quarter': partial(periphery, fraction=.25), 'sides': side_view}


def panel(dataset, annotations):
  routes = {}
  clips = []
  for key, record in annotations.items():
    if len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
      raise ValueError('invalid local segment key')
    kind, split, start = record['scene'], record['split'], record['first']
    if kind not in SCENES or split not in SPLITS or type(start) is not int or start < WARMUP:
      raise ValueError('invalid scene annotation')
    folder = dataset/key
    route = json.loads((folder/'complete.json').read_text())['route_group']
    if not route or routes.setdefault(route, split) != split:
      raise ValueError('route crosses development and validation')
    clips.append((folder, route, kind, split, start))
  if set(routes.values()) != set(SPLITS):
    raise ValueError('both route splits required')
  return clips


def references(log_path):
  # Labels only. No future car state or control data enters inference.
  acceleration, active = [], []
  for e in events(log_path):
    if e.which() == 'carState':
      c = e.carState
      valid = e.valid and c.canValid and not c.canTimeout and str(c.gearShifter) == 'drive' and np.isfinite(c.aEgo)
      acceleration.append((e.logMonoTime, c.aEgo if valid else None))
    elif e.which() == 'carControl':
      active.append((e.logMonoTime, not e.valid or e.carControl.longActive))
  return sorted(acceleration, key=lambda r: r[0]), sorted(active, key=lambda r: r[0])


def vehicle_long_time(stream):
  """Static CarParams may be repeated late in a segment. Reject missing or inconsistent values."""
  delays = {e.carParams.longitudinalActuatorDelay for e in stream if e.which() == 'carParams' and e.valid}
  if len(delays) != 1:
    raise ValueError('missing or conflicting longitudinal delay')
  delay = delays.pop()
  if not np.isfinite(delay) or delay < 0:
    raise ValueError('invalid longitudinal delay')
  # modeld.py long_delay + frame_delay + action_delay (LONG_SMOOTH_SECONDS and 1.5 * DT_MDL).
  return delay + .3 + 1.5 * .05


def target(records, stamp, seconds=.3):
  """Match the selected ETCW action_t to observed acceleration, with a +/- 25 ms averaging window."""
  accel, control = records
  t = stamp + round(seconds * 1e9)
  def fresh(rows, first, last):
    i = bisect_left(rows, first, key=lambda r: r[0])
    j = bisect_left(rows, last, key=lambda r: r[0])
    times = [first, *(x for x, _ in rows[i:j]), last]
    if i == j or max(b-a for a, b in zip(times, times[1:], strict=False)) > 25_000_000:
      raise ValueError('missing reference time coverage')
    return [v for _, v in rows[i:j]]
  if any(fresh(control, stamp-10_000_000, t+25_000_000)):
    raise ValueError('longitudinal assistance or invalid control sample')
  values = fresh(accel, t-25_000_000, t+25_000_000)
  if None in values:
    raise ValueError('invalid vehicle state')
  return float(np.mean(values))


def selected_pairs(rows, first):
  selected = [r for r in rows if first-WARMUP <= r[0] < first+COUNT]
  if not window(selected, WARMUP+COUNT):
    raise ValueError('requested event is not continuous')
  return selected


def run_clip(engine, folder, route, first, *, vehicle_timing=False):
  if verify(folder) != route:
    raise ValueError('segment changed')
  path = folder/'rlog.zst'
  rows = selected_pairs(pairs(events(path), with_timing=True), first)
  label = references(path)
  seconds = vehicle_long_time(events(path)) if vehicle_timing else .3
  engine.set_long_time(seconds)
  actual = [target(label, row[7], seconds) for row in rows[WARMUP:]]
  road, wide = folder/'fcamera.hevc', folder/'ecamera.hevc'
  size = dimensions(road)
  if dimensions(wide) != size:
    raise ValueError('camera sizes differ')
  engine.reset(len(VIEWS))
  prev = None
  predictions = []
  with stream(road, size, rows[0][0], len(rows)) as read_a, stream(wide, size, rows[0][1], len(rows)) as read_b:
    for n, row in enumerate(rows):
      _offroad()
      if row[2] != prev:
        prev = row[2]
        warps = [CameraWarp(size, prev, expanded=False, periphery=fn) for fn in VIEWS.values()]
      a, b = read_a(), read_b()
      outputs = [engine.step(i, warp(a, b)) for i, warp in enumerate(warps)]
      if n >= WARMUP:
        predictions.append([[*out['action'][0], *out['lead_prob'].ravel()] for out in outputs])
  return scores(np.asarray(predictions, np.float64), np.asarray(actual)), seconds


def scores(pred, actual):
  if pred.shape != (COUNT, len(VIEWS), 5) or actual.shape != (COUNT,) or not np.isfinite(pred).all() or not np.isfinite(actual).all():
    raise ValueError('invalid prediction or target')
  diff = np.abs(pred - pred[:, :1])
  return np.stack([np.abs(pred[:, :, 1]-actual[:, None]).mean(axis=0), diff[:, :, 0].mean(axis=0),
                   diff[:, :, 2:].mean(axis=(0, 2)), np.abs(np.diff(pred[:, :, 1], axis=0)).mean(axis=0)], axis=1)


def evaluate(engine, clips, split, *, vehicle_timing=False):
  horizons = set()
  groups = defaultdict(list)
  for folder, route, kind, role, first in clips:
    if role == split:
      result, seconds = run_clip(engine, folder, route, first, vehicle_timing=vehicle_timing)
      horizons.add(seconds)
      groups[kind].append(result)
      groups['all'].append(result)
  if not all(groups.get(k) for k in SCENES):
    raise ValueError('missing scene category')
  results = {}
  for kind, values in groups.items():
    per_clip = np.asarray(values)
    improved = (per_clip[:, :, 0] < per_clip[:, :1, 0]).sum(axis=0)
    results[kind] = {'clips': len(values), 'means': dict(zip(VIEWS, per_clip.mean(axis=0).tolist(), strict=True)),
                     'lower_mae_than_stock': dict(zip(VIEWS, improved.tolist(), strict=True))}
  return {'long_action_seconds': sorted(horizons), 'vehicle_timing': vehicle_timing,
          'split': split, 'frames_per_clip': COUNT, 'backend': engine.backend,
          'metrics': ['observed_accel_mae', 'lateral_delta_stock', 'lead_delta_stock', 'longitudinal_frame_delta'],
          'scenes': results}


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('dataset', type=Path)
  parser.add_argument('annotations', type=Path)
  parser.add_argument('--model', type=Path, required=True)
  parser.add_argument('--split', choices=SPLITS, required=True)
  parser.add_argument('--vehicle-long-time', action='store_true',
                      help='match longitudinal action_t and label time to recorded CarParams plus modeld delays')
  backend = parser.add_mutually_exclusive_group(required=True)
  backend.add_argument('--onnx', type=Path)
  backend.add_argument('--infer-rx9060', action='store_true')
  args = parser.parse_args()
  _offroad()
  clips = panel(args.dataset, json.loads(args.annotations.read_text()))
  from .paired import PairedETCW, SceneONNX
  runner = PairedETCW(args.model) if args.infer_rx9060 else SceneONNX(args.model, args.onnx)
  artifact(args.model)
  print(json.dumps(evaluate(runner, clips, args.split, vehicle_timing=args.vehicle_long_time), allow_nan=False))
