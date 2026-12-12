"""Fit or verify the offline 1R low-speed motion extension on private EV6 recordings."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from .learning_data import CURRENT, FRAME, MOTION, RUN, collect
from .low_speed import END, SLOW, Motion, fit_motion
from .residual import Residual, differences, fit

PARENT = 'ev6-research.shadow.json'
CHILD = 'ev6-motion.shadow.json'


def summary(errors):
  values = np.abs(errors)
  return {'mae': float(values.mean()), 'p95': float(np.percentile(values, 95)),
          'p99': float(np.percentile(values, 99)), 'maximum': float(values.max())}


def compare(rows, parent, motion):
  x, current, frame, run = rows[:, :18], rows[:, CURRENT], rows[:, FRAME], rows[:, RUN]
  previous = parent.predict(x, frame, run)[:, 1]
  estimates = motion.forecasts(x, current, frame, run, previous)
  speed = x[:, 0]
  np.testing.assert_array_equal(estimates['network'][speed >= END], previous[speed >= END])
  predictions = {'demand': x[:, 1], 'persistence': current, 'previous': previous, **estimates}
  # Same eligibility, endpoint checks and NumPy percentile convention as Preview 1R.
  indices, _ = differences(rows)
  if not len(indices):
    raise ValueError('empty replay')
  masks = {'slow': speed <= SLOW, 'transition': (speed > SLOW) & (speed < END),
           'unchanged': speed >= END, 'all': np.ones(len(speed), bool)}
  result = {}
  for group, mask in masks.items():
    selected = indices[mask[indices]]
    if not len(selected):
      continue
    target = rows[selected, MOTION]
    stats = {name: summary(pred[selected]-target) for name, pred in predictions.items()}
    # Sensitivity to a single run dominating the pooled percentile.
    runs = np.unique(run[selected])
    result[group] = {'pairs': len(selected), 'runs': len(runs), **stats}
    if group == 'slow' and len(runs) > 1:
      errors = abs(estimates['network'][selected]-target)
      without = [np.percentile(errors[run[selected] != key], 95) for key in runs]
      result[group]['omit_one_run_p95_range'] = [float(min(without)), float(max(without))]
  return result


def check_trips(trips):
  seen = set()
  for rows in trips:
    identifiers = set(rows[:, RUN])
    if seen.intersection(identifiers):
      raise ValueError('overlapping trip blocks')
    seen.update(identifiers)


def folds(trips):
  check_trips(trips)
  eligible = [i for i, t in enumerate(trips) if len(differences(t)[0])]
  if len(eligible) < 4:
    raise ValueError('insufficient trips for rotation')
  result = []
  for index, test in enumerate(eligible):
    val = eligible[index-1]
    training = [trips[i] for i in eligible if i not in (val, test)]
    parent, epoch, _ = fit(training, trips[val])
    motion = fit_motion(training)
    result.append({'test': test, 'validation': val, 'parent_epoch': epoch, 'scores': compare(trips[test], parent, motion)})
  return result


def verify(folder, digest, trips):
  check_trips(trips)
  with (folder/PARENT).open('rb') as f:
    parent_digest = sha256(f.read(65537)).hexdigest()
  motion = Motion.load(folder/CHILD, digest, parent_digest)
  parent = Residual.load(folder/PARENT, parent_digest)
  usable = [t for t in trips if len(differences(t)[0])]
  if not usable:
    raise ValueError('no continuously labeled samples')
  return {'offline_only': True, 'parent_sha256': parent_digest, 'motion_sha256': digest,
          'trips': [compare(t, parent, motion) for t in usable],
          'pooled': compare(np.concatenate(usable), parent, motion)}


def experiment(trips, output, *, cross_validation=False):
  check_trips(trips)
  if len(trips) < 5 or any(not len(differences(t)[0]) for t in trips[-3:]):
    raise ValueError('need usable validation and two test trips after training')
  training = [t for t in trips[:-3] if len(differences(t)[0])]
  parent, epoch, _ = fit(training, trips[-3])
  child = fit_motion(training)
  output.mkdir(parents=True, exist_ok=False)
  parent_digest = parent.export(output/PARENT)
  digest = child.export(output/CHILD, parent_digest)
  # Score the reloaded files, not mutable optimizer state.
  result = verify(output, digest, trips[-2:])
  result['parent_epoch'] = epoch
  result['validation'] = compare(trips[-3], parent, child)
  result['training'] = []
  for t in training:
    a, _ = differences(t)
    result['training'].append({'slow': int(np.sum(t[a, 0] <= SLOW)), 'up_to_40': int(np.sum(t[a, 0] <= END))})
  if cross_validation:
    result['folds'] = folds(trips)
  (output/'motion-scores.json').write_text(json.dumps(result, indent=2, allow_nan=False)+'\n', encoding='utf-8')
  return result


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('mode', choices=('train', 'verify'))
  parser.add_argument('recordings', type=Path)
  parser.add_argument('artifacts', type=Path)
  parser.add_argument('--workers', type=int, choices=range(1, 9), default=1)
  parser.add_argument('--cross-validation', action='store_true')
  parser.add_argument('--sha256', help='expected motion artifact digest for verify')
  args = parser.parse_args()
  folder = args.artifacts.resolve()
  if args.mode == 'train':
    root = Path(__file__).resolve().parents[3]
    if args.sha256 or folder.exists() or (folder.is_relative_to(root) and not folder.is_relative_to(root/'.analysis')):
      parser.error('train needs a new private output folder and no digest argument')
    report = experiment(collect(args.recordings, args.workers), folder, cross_validation=args.cross_validation)
  else:
    if args.cross_validation or not args.sha256:
      parser.error('verify requires --sha256 and never trains folds')
    report = verify(folder, args.sha256, collect(args.recordings, args.workers))
  print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == '__main__':
  main()
