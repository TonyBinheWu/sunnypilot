"""Compare fixed and response-aware bend previews on local rlog segments only."""
import argparse
from collections import Counter, defaultdict
import json
from statistics import median

from .kia_corner import KiaCorner
from .log_report import events

SERVICES = ('carState', 'carControl', 'controlsState', 'carOutput', 'selfdriveState', 'carParams', 'modelV2')


def samples(records):
  # CarParams is a static segment descriptor published about once per 50s.
  # Admit it only if the whole segment has one consistent configuration.
  # All dynamic signals must still be at or before model publication.
  ordered = []
  latest = {}
  configuration = None
  for event in records:
    name = event.which()
    if name == 'carParams':
      cp = event.carParams
      identity = (cp.brand, cp.carFingerprint, str(cp.steerControlType), cp.flags, cp.wheelbase, cp.steerRatio,
                  cp.minSteerSpeed, cp.openpilotLongitudinalControl, cp.dashcamOnly, cp.notCar)
      if not event.valid or (configuration is not None and configuration != identity):
        raise ValueError('invalid or changing car configuration')
      configuration = identity
      latest[name] = (0, True, cp)
    elif name in SERVICES:
      ordered.append((event.logMonoTime, name, event.valid, getattr(event, name)))
  for stamp, key, valid, data in sorted(ordered, key=lambda item: item[0]):
    latest[key] = (stamp, valid, data)
    if key == 'modelV2' and len(latest) == len(SERVICES):
      fresh = all(ok and (k == 'carParams' or stamp - t <= 100_000_000)
                  for k, (t, ok, _) in latest.items())
      fresh = fresh and 0 < data.timestampEof <= stamp and stamp - data.timestampEof <= 150_000_000
      yield stamp / 1e9, fresh, tuple(latest[k][2] for k in SERVICES)


def summarize(rows):
  return {
    'confirmed': len(rows),
    'earlier_frames': sum(result.earlier > 0 for _, _, result in rows),
    'max_earlier_ms': round(max(result.earlier for _, _, result in rows) * 1000),
    'median_deficit_pct': round(median(result.deficit for _, _, result in rows) * 100, 1),
    'qualified_frames': sum(result.prepare_speed is not None for _, _, result in rows),
    'max_qualified_delta_kph': round(3.6 * max(v - (result.prepare_speed or v) for _, v, result in rows), 2),
    'fixed_below_speed': sum(result.fixed < v - .2 for _, v, result in rows),
    'adaptive_below_speed': sum(result.adaptive < v - .2 for _, v, result in rows),
    'max_below_speed_kph': round(3.6 * max(max(0., v - result.adaptive) for _, v, result in rows), 2),
    'qualified_windows': qualified_windows(rows),
  }


def qualified_windows(rows):
  count = 0
  previous = None
  for frame, _, result in rows:
    if result.prepare_speed is not None:
      count += int(previous is None or frame != previous + 1)
      previous = frame
  return count


def replay(records):
  policy = KiaCorner()
  reasons = Counter()
  groups = defaultdict(list)
  platform = None
  for t, fresh, values in samples(records):
    cs, cc, controls, output, sd, cp, model = values
    platform = (cp.carFingerprint, str(cp.steerControlType))
    result = policy.update(t, cp, cs, cc, output.actuatorsOutput, controls, model, sd.enabled, fresh=fresh)
    reasons[result.reason] += 1
    if result.entry_in is not None:
      group = 'both_active' if result.longitudinal else 'lateral_only_diagnostic'
      groups[group].append((model.frameId, cs.vEgo, result))
  if platform is None:
    raise ValueError('missing synchronized rlog services')
  return {'vehicle': platform[0], 'steering': platform[1], 'frames': sum(reasons.values()),
          'reasons': dict(reasons), **{name: summarize(rows) for name, rows in groups.items()}}


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('logs', nargs='+')
  args = parser.parse_args()
  for index, path in enumerate(args.logs):
    print(json.dumps({'segment': index, **replay(events(path))}), flush=True)


if __name__ == '__main__':
  main()
