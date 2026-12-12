"""Train a shadow-only EV6 residual model from local route--segment.zst rlogs."""
import argparse
import json
from pathlib import Path

import numpy as np

from .learning_data import COMMAND, MOTION, CURRENT, PHASE, FRAME, RUN, collect
from .network import DIGEST
from .residual import LIMITS, Residual, baseline, differences, examples, features, fit, remove_offset


def linear_control(trips):
  """Ridge comparator using identical features and trip weighting."""
  blocks = [examples(rows) for rows in trips]
  coeff = []
  for i in (0, 1):
    parts = [((b-a if i == 0 else a), y[:, i]) for a, b, y in blocks]
    x = np.concatenate([z/len(z)**.25 for z, _ in parts])
    y = np.concatenate([target/len(target)**.25 for _, target in parts])
    coeff.append(np.linalg.solve(x.T @ x + .01*np.eye(x.shape[1]), x.T @ y))
  return np.column_stack(coeff)


def metrics(errors):
  return {name: {'mae': float(abs(v).mean()), 'p95': float(np.percentile(abs(v), 95))}
          for name, v in errors.items()}


def evaluate(rows, network, linear=None):
  # Predictions depend only on the ordered 18 inputs and their frame boundaries.
  x = rows[:, :18]
  frame, run = rows[:, FRAME], rows[:, RUN]
  base = baseline(x)
  candidate = network.predict(x, frame, run)
  models = {'base': base, 'network': candidate}
  if linear is not None:
    models['linear'] = base+remove_offset(np.clip(features(x) @ linear, -LIMITS, LIMITS), frame, run)
  a, b = differences(rows)
  if not len(a):
    raise ValueError('empty comparison')
  groups = {'all': np.ones(len(rows), bool), 'straight': (x[:, 0] >= 80/3.6) & (abs(rows[:, CURRENT]) <= .008*x[:, 0])
            & (abs(x[:, 1]) <= .25), 'slow': x[:, 0] <= 30/3.6, 'roll': abs(x[:, 3]) >= np.deg2rad(2)}
  groups.update({label: rows[:, PHASE] == i for i, label in enumerate(('entry', 'middle', 'exit'), 1)})
  result = {}
  for name, selection in groups.items():
    start, end = a[selection[a]], b[selection[a]]
    if not len(start):
      continue
    observed = rows[end, COMMAND]-rows[start, COMMAND]
    motion = {k: y[start, 1]-rows[start, MOTION] for k, y in models.items()}
    motion['persistence'] = rows[start, CURRENT]-rows[start, MOTION]
    result[name] = {
      'pairs': len(start),
      'change': metrics({k: y[end, 0]-y[start, 0]-observed for k, y in models.items()}),
      'level': metrics({k: y[start, 0]-rows[start, COMMAND] for k, y in models.items()}),
      'motion': metrics(motion),
    }
  one, two = differences(rows, gap=1)
  result['step'] = metrics({'base': base[two, 0]-base[one, 0], 'network': candidate[two, 0]-candidate[one, 0]})
  result['max_correction'] = np.max(abs(candidate-base), axis=0).tolist()
  return result


def cross_validate(trips):
  # Every usable trip is evaluated once. Rotate a distinct validation trip
  # for early stopping; no fold's test examples enter its optimizer.
  eligible = [i for i, t in enumerate(trips) if len(differences(t)[0])]
  if len(eligible) < 4:
    raise ValueError('too few trips for cross-validation')
  folds = []
  for index, test in enumerate(eligible):
    val = eligible[index-1]
    train = [trips[i] for i in eligible if i not in (val, test)]
    model, epoch, _ = fit(train, trips[val])
    folds.append({'test': test, 'validation': val, 'epoch': epoch,
                  'scores': evaluate(trips[test], model, linear_control(train))})
  return folds


def experiment(trips, output, *, cross_validation=False):
  """Chronological trip order. Reserve last two trips for scoring, preceding trip for validation."""
  if len(trips) < 5:
    raise ValueError('need at least five independent trips')
  train = [rows for rows in trips[:-3] if len(differences(rows)[0])]
  if len(train) < 2:
    raise ValueError('need at least two usable training trips')
  validation = trips[-3]
  # RUN is globally unique per uninterrupted block after collect(). Check again
  # before concatenation so that no examples can straddle split boundaries.
  seen = set()
  for rows in trips:
    ids = set(rows[:, RUN])
    if seen.intersection(ids):
      raise ValueError('overlapping trip blocks')
    seen.update(ids)
  model, epoch, history = fit(train, validation)
  linear = linear_control(train)
  out = Path(output)
  out.mkdir(parents=True, exist_ok=False)
  file = out/'ev6-research.shadow.json'
  digest = model.export(file)
  restored = Residual.load(file, digest)
  check = validation[:1024, :18]
  np.testing.assert_array_equal(restored.delta(check), model.delta(check))
  report = {
    'offline_only': True, 'base_sha256': DIGEST, 'candidate_sha256': digest,
    'pairs_by_trip': [len(differences(rows)[0]) for rows in trips],
    'training_trips': len(train), 'epoch': epoch, 'history': history,
    'validation': evaluate(validation, restored, linear),
    'test_trips': [evaluate(t, restored, linear) for t in trips[-2:]],
    'test': evaluate(np.concatenate(trips[-2:]), restored, linear),
  }
  if cross_validation:
    report['folds'] = cross_validate(trips)
  (out/'scores.json').write_text(json.dumps(report, indent=2, allow_nan=False)+'\n', encoding='utf-8')
  return report


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('folder', type=Path)
  parser.add_argument('output', type=Path, help='new private output folder outside git or under .analysis')
  parser.add_argument('--cross-validation', action='store_true')
  parser.add_argument('--workers', type=int, choices=range(1, 9), default=1)
  args = parser.parse_args()
  root = Path(__file__).resolve().parents[3]
  out = args.output.resolve()
  if out.exists() or (out.is_relative_to(root) and not out.is_relative_to(root/'.analysis')):
    parser.error('choose a new private folder under .analysis or outside the checkout')
  report = experiment(collect(args.folder, args.workers), out, cross_validation=args.cross_validation)
  print(json.dumps(report['test']['all'], allow_nan=False, indent=2))


if __name__ == '__main__':
  main()
