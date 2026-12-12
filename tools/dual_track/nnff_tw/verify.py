"""Read-only replay of a pinned shadow artifact. No optimization or deployment."""
import argparse
import json
from pathlib import Path

import numpy as np

from .learning_data import collect
from .network import DIGEST
from .residual import Residual, differences
from .train import evaluate


def findings(scores):
  issues = []
  for group in ('all', 'slow', 'straight', 'roll', 'entry', 'middle', 'exit'):
    if group not in scores:
      issues.append(group+'.insufficient')
      continue
    for key in ('change', 'level', 'motion'):
      m = scores[group][key]
      for metric in ('mae', 'p95'):
        if m['network'][metric] > m['base'][metric]:
          issues.append(f'{group}.{key}.{metric}')
  return issues


def verify(path, expected_digest, trips):
  model = Residual.load(path, expected_digest)
  rows = [r for r in trips if len(differences(r)[0])]
  if not rows:
    raise ValueError('no continuously labeled samples')
  scores = evaluate(np.concatenate(rows), model)
  return {'offline_only': True, 'candidate_sha256': expected_digest, 'base_sha256': DIGEST,
          'usable_trips': len(rows), 'scores': scores, 'findings': findings(scores)}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('folder', type=Path)
  parser.add_argument('candidate', type=Path)
  parser.add_argument('sha256')
  parser.add_argument('--workers', type=int, choices=range(1, 9), default=1)
  args = parser.parse_args()
  print(json.dumps(verify(args.candidate, args.sha256, collect(args.folder, args.workers)), allow_nan=False, indent=2))


if __name__ == '__main__':
  main()
