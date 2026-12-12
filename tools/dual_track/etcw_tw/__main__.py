"""Verify the baseline and evaluate an offline preview. Never opens a device or updates settings."""
import argparse
import json
from pathlib import Path

from . import MODEL, NAME
from .decoder import benchmark, verify_base
from .evaluation import Scorer
from .recording import frames


def evaluate(base, segments, iterations):
  digest = verify_base(base)
  report = {'name': NAME, 'base': MODEL, 'sha256': digest, 'offline_only': True,
            'retrained': False, 'decoder_microbenchmark': benchmark(iterations)}
  if segments:
    from ..log_report import events
    scorer = Scorer()
    seen = set()
    for path in segments:
      path = Path(path).resolve(strict=True)
      if path in seen:
        raise ValueError('duplicate recording')
      seen.add(path)
      scorer.segment(frames(events(path)))
    if not scorer.counts['accepted']:
      raise ValueError('no current, matched ETCW camera/model samples')
    report['replay'] = scorer.report()
  return report


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--base', type=Path, required=True, help='local copy of the original ETCW plain artifact')
  parser.add_argument('--iterations', type=int, default=1000)
  parser.add_argument('segments', nargs='*', type=Path, help='local unpacked, zstd or bzip2 rlog segments')
  args = parser.parse_args()
  print(json.dumps(evaluate(args.base, args.segments, args.iterations), allow_nan=False, indent=2))
