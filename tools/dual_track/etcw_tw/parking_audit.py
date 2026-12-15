"""Offline radar input audit by gear. No vehicle motion or clearance prediction."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import json
from pathlib import Path

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import road_context
from ..full_view import events, radar_points


def examine(stream):
  states, messages = [], []
  for event in stream:
    if event.which() == 'carState':
      car = event.carState
      speed = car.vEgo if str(car.gearShifter) == "drive" else abs(car.vEgo)
      keep = event.valid and car.canValid and not car.canTimeout and 0 <= speed <= 10/3.6
      states.append((event.logMonoTime, str(car.gearShifter) if keep else None))
    elif event.which() == 'liveTracks':
      valid = event.valid and not any(event.liveTracks.errors.to_dict().values())
      points = radar_points(event)
      sources = [str(p.radarSource) for p in event.liveTracks.points] if valid else []
      messages.append((event.logMonoTime, valid, points, sources))
  states.sort(key=lambda r: r[0])
  totals = defaultdict(Counter)
  for stamp, valid, points, sources in messages:
    idx = bisect_right(states, stamp, key=lambda r: r[0])-1
    if idx < 0 or stamp-states[idx][0] > 100_000_000 or states[idx][1] not in ('drive', 'reverse', 'park'):
      continue
    stats = totals[states[idx][1]]
    stats['messages'] += 1
    if not valid:
      stats['invalid'] += 1
      continue
    fields = road_context(0., points, width=162)[2:].reshape(32, 5)
    packed = fields[fields[:, 4] == 1]
    stats['packable_messages'] += int(len(packed) > 0)
    stats['messages_with_negative_d'] += int(any(p[0] < 0 for p in points))
    stats['messages_with_corner'] += int(any(s.startswith('corner') for s in sources))
    # This diagnostic window is relative to the front bumper, not the vehicle's swept volume.
    stats['messages_in_front_window'] += int(any(0 < d < 3 and abs(y) < 1.5 for d, y, *_ in points))
    stats['points'] += len(points)
    stats['packed_points'] += len(packed)
    stats['nonpositive_d'] += sum(d <= 0 for d, *_ in points)
    usable = [(p, s) for p, s in zip(points, sources, strict=True) if 0 < p[0] < 150 and abs(p[1]) < 15 and np.isfinite(p[2])]
    kept = sorted(usable, key=lambda row: row[0][0])[:32]
    if len(kept) != len(packed):
      raise ValueError('road context contract changed')
    stats['corner_points'] += sum(s.startswith('corner') for s in sources)
    stats['packed_corner_points'] += sum(s.startswith('corner') for _, s in kept)
    stats['over_capacity'] += max(0, len(usable)-32)
  return dict(totals)


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('log', type=Path)
  print(json.dumps(examine(events(parser.parse_args().log))))
