"""Check message coverage for the 162-value input. Counts are not ground truth or clearance."""
import argparse
from bisect import bisect_right
from collections import Counter
import json
from pathlib import Path

from openpilot.sunnypilot.modeld_v2.foveation import road_context
from ..full_view import events, radar_points, verify
from .scenes import panel


def coverage(stream):
  cars, tracks = [], []
  unavailable = set()
  for event in stream:
    key = event.which()
    if key == 'carParams' and event.valid:
      unavailable.add(event.carParams.radarUnavailable)
    elif key == 'carState':
      car = event.carState
      valid = event.valid and car.canValid and not car.canTimeout
      cars.append((event.logMonoTime, valid and str(car.gearShifter) == 'drive' and 0 <= car.vEgo <= 10/3.6))
    elif key == 'liveTracks':
      valid = event.valid and not any(event.liveTracks.errors.to_dict().values())
      tracks.append((event.logMonoTime, valid, radar_points(event)))
  cars.sort(key=lambda c: c[0])
  counts = Counter(clips=1, radar_unavailable=int(unavailable == {True}), ambiguous_params=int(len(unavailable) != 1),
                   low_messages=0, low_valid=0, low_with_points=0, low_packable=0)
  for stamp, valid, points in tracks:
    idx = bisect_right(cars, stamp, key=lambda c: c[0])-1
    if idx < 0 or not cars[idx][1] or stamp-cars[idx][0] > 100_000_000:
      continue
    counts['low_messages'] += 1
    if valid:
      counts['low_valid'] += 1
      counts['low_with_points'] += int(bool(points))
      counts['low_packable'] += int(road_context(0., points)[6::5].any())
  counts['clips_with_low_messages'] = int(counts['low_messages'] > 0)
  return counts


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('dataset', type=Path)
  parser.add_argument('annotations', type=Path)
  args = parser.parse_args()
  total = Counter()
  for folder, route, *_ in panel(args.dataset, json.loads(args.annotations.read_text(encoding='utf8'))):
    if verify(folder) != route:
      raise ValueError('segment changed')
    total.update(coverage(events(folder/'rlog.zst')))
  print(json.dumps(total))


if __name__ == '__main__':
  main()
