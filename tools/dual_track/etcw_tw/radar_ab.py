"""Compare matched, independently warmed Kronos captures. No control outputs or model updates."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

import numpy as np

from . import fusion, fusion_replay as replay, scenes


def compare(data, record, truth):
  replay.validate(data)
  present = data['context'][:, 0, 6::5].any(axis=1)
  if not present.any() or truth.shape != (scenes.COUNT,) or not np.isfinite(truth).all():
    raise ValueError('no radar contrast or invalid labels')
  actual = replay.verified_actions(data, 'kronos', record)
  with replay.masked_radar(data):
    masked = replay.verified_actions(data, 'kronos', record['without_radar'])
  diff = np.abs(actual.astype(float) - masked)
  error = np.abs(np.stack((actual[:, 1], masked[:, 1]), axis=1) - truth[:, None])
  return {'frames': len(diff), 'with_radar': int(present[scenes.WARMUP:].sum()),
          'changed': (diff != 0).sum(0).tolist(), 'peak_change': diff.max(0).tolist(),
          'mae': error.mean(0).tolist(), 'peak_error': error.max(0).tolist()}


def evaluate(clips, captures, *, recover_ev6=False):
  fusion.desktop()
  groups = defaultdict(list)
  for i, clip in enumerate(clips):
    folder, _, scene, split, _ = clip
    record = json.loads((captures/f'{i}.json').read_text(encoding='utf8'))
    data = replay.sequence(clip, recover_ev6=recover_ev6)
    labels = scenes.references(folder/'rlog.zst')
    truth = np.array([scenes.target(labels, int(row['stamp']), float(row['delay'])) for row in data[scenes.WARMUP:]])
    result = compare(data, record, truth)
    for group in (split, f'{split}_{scene}'):
      groups[group].append(result)
    print('verified', i, split, scene, flush=True)
  return summarize(groups, recover_ev6)


def summarize(groups, recover_ev6):
  results = {}
  for name, items in groups.items():
    counts = {key: np.sum([x[key] for x in items], axis=0).tolist() for key in ('frames', 'with_radar', 'changed')}
    peaks = {key: np.max([x[key] for x in items], axis=0).tolist() for key in ('peak_change', 'peak_error')}
    results[name] = dict(counts, **peaks, clips=len(items), mae=np.mean([x['mae'] for x in items], axis=0).tolist())
  return {'model': replay.sha('kronos'), 'source': 'ev6_can_replay' if recover_ev6 else 'native',
          'change_order': ['lateral', 'longitudinal'], 'error_order': ['with_radar', 'without_radar'],
          'driving_validated': False, 'results': results}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  for key in ('dataset', 'panel', 'captures', 'output'):
    parser.add_argument('--'+key, type=Path, required=True)
  parser.add_argument('--recover-ev6', action='store_true')
  args = parser.parse_args()
  clips = scenes.panel(args.dataset, json.loads(args.panel.read_text(encoding='utf8')))
  report = evaluate(clips, args.captures, recover_ev6=args.recover_ev6)
  with args.output.open('x') as stream:
    json.dump(report, stream, allow_nan=False, indent=2)


if __name__ == '__main__':
  main()
