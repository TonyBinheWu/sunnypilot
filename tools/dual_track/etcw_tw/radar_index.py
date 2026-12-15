"""Index fresh radar coverage on an authorized local desktop dataset. No uploads or model changes."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

from openpilot.sunnypilot.modeld_v2.foveation import road_context
from . import scenes
from .fusion import desktop


def candidate(rows, labels, delay):
  """Pick a continuous human-longitudinal window for review, without guessing the scene or split."""
  streak = 0
  score = 0
  best = None
  recent = []
  for i, row in enumerate(rows):
    if i and (any(row[k] != rows[i-1][k]+1 for k in (0, 1, 6)) or not 30_000_000 <= row[7]-rows[i-1][7] <= 70_000_000):
      streak = 0
    streak += 1
    present = bool(road_context(0., row[4])[6::5].any())
    recent.append(present)
    score += present
    if i >= scenes.COUNT:
      score -= recent[i-scenes.COUNT]
    if streak < scenes.WARMUP+scenes.COUNT or score <= (best or {}).get('scored_with_radar', 0):
      continue
    window = rows[i-scenes.COUNT+1:i+1]
    try:
      for item in window:
        scenes.target(labels, item[7], delay)
    except ValueError:
      continue
    best = {'first': window[0][0], 'scored_with_radar': score}
  return best


def analyze(folder, recover):
  route = scenes.verify(folder)
  if not route:
    raise ValueError('missing route')
  path = folder/'rlog.zst'
  stats = Counter(segments=1)
  delays = set()

  def collect():
    for event in scenes.events(path):
      key = event.which()
      if key == 'liveTracks':
        stats['radar_messages'] += 1
        if not event.valid or any(event.liveTracks.errors.to_dict().values()):
          stats['invalid_messages'] += 1
        else:
          stats['native_nonempty'] += int(bool(event.liveTracks.points))
          stats['display_only'] += int(bool(event.liveTracks.displayPoints) and not event.liveTracks.points)
          for source in {str(p.radarSource) for p in event.liveTracks.points}:
            stats['messages_'+source] += 1
      elif key == 'carParams' and event.valid:
        delays.add(event.carParams.longitudinalActuatorDelay)
      yield event

  if recover:
    from .ev6_scans import Archive
    archive = Archive()
    rows = archive.recover(scenes.pairs(archive.read(collect()), with_timing=True))
  else:
    rows = scenes.pairs(collect(), with_timing=True)
  stats['aligned_frames'] = len(rows)
  stats['with_limit'] = sum(r[5] > 0 for r in rows)
  stats['with_radar'] = sum(int(road_context(0., r[4])[6::5].any()) for r in rows)
  best = None
  if stats['with_radar'] and len(delays) == 1:
    delay = scenes.vehicle_long_time(scenes.events(path))
    best = candidate(rows, scenes.references(path), delay)
  stats['review_candidates'] = int(best is not None)
  return {'counts': dict(stats), 'candidate': best}


def fingerprint(folder):
  stamp = hashlib.sha256()
  for name in ('complete.json', 'rlog.zst', 'fcamera.hevc', 'ecamera.hevc'):
    path = folder/name
    if path.is_symlink() or not path.is_file():
      raise ValueError('not a regular recording')
    if name == "complete.json":
      stamp.update(path.read_bytes())
    stat = path.stat()
    stamp.update(str((stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)).encode())
  return stamp.hexdigest()


def refresh(root, output, *, recover=False, keys=None):
  desktop()
  import capnp
  import zstandard
  if output.resolve().is_relative_to(root.resolve()):
    raise ValueError('keep the index outside the immutable dataset')
  source = 'ev6_can_replay' if recover else 'native'
  index = {'version': 1, 'source': source, 'records': {}}
  cached, old = {}, {}
  if output.exists():
    cached = json.loads(output.read_text(encoding='utf8'))
    if cached['source'] != source or cached['version'] != index['version']:
      raise ValueError('use a separate index for each radar source')
    old = cached['records']
  counts = Counter(rejected=0, segments=0, review_candidates=0)
  for folder in sorted(root.iterdir()):
    key = folder.name
    if (not re.fullmatch('[a-f0-9]{64}', key) or (keys is not None and key not in keys) or folder.is_symlink()
        or not (folder/'complete.json').is_file()):
      continue
    try:
      signature = fingerprint(folder)
      record = old.get(key)
      if not record or record['signature'] != signature:
        record = dict(analyze(folder, recover), signature=signature)
        if fingerprint(folder) != signature:
          raise ValueError('recording changed during scan')
      counts.update(record['counts'])
      index['records'][key] = record
    except (ValueError, OSError, KeyError, TypeError, capnp.KjException, zstandard.ZstdError):
      counts['rejected'] += 1
  index['counts'] = dict(counts)
  output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
  if index != cached:
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
      temp = Path(tmp)/'index.json'
      temp.touch(mode=0o600)
      temp.write_text(json.dumps(index, allow_nan=False), encoding='utf8')
      os.replace(temp, output)
  return dict(counts)


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('dataset', type=Path)
  parser.add_argument('output', type=Path)
  parser.add_argument('--panel', type=Path, help='only include these reviewed segment keys')
  parser.add_argument('--recover-ev6', action='store_true', help='historical EV6 data only')
  parser.add_argument('--watch', action='store_true', help='refresh every five minutes while running')
  args = parser.parse_args()
  while True:
    keys = set(json.loads(args.panel.read_text(encoding='utf8'))) if args.panel else None
    result = refresh(args.dataset, args.output, recover=args.recover_ev6, keys=keys)
    print(json.dumps(result), flush=True)
    if not args.watch:
      break
    time.sleep(300)


if __name__ == '__main__':
  main()
