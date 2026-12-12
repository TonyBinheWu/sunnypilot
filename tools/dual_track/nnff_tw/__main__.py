"""Print only aggregate scores for an explicit local folder of single-segment rlogs."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path

from .metrics import Stats
from .replay import segment


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('folder', type=Path)
  parser.add_argument('--workers', type=int, choices=range(1, 9), default=1)
  args = parser.parse_args()
  paths = sorted(args.folder.glob('*.zst'))
  if not paths:
    parser.error('expected a local directory containing .zst rlog segments')
  stats = Stats()
  with ProcessPoolExecutor(args.workers) as pool:
    for result in pool.map(segment, paths):
      stats.merge(result)
  print(json.dumps(stats.report(), ensure_ascii=False, allow_nan=False, indent=2))


if __name__ == '__main__':
  main()
