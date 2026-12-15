"""Offline signed front-bumper clearance audit. Never infer metres from pixels."""
import argparse
import json
import math
from dataclasses import dataclass
from pathlib import Path

MAX_GAP = .15  # seconds between reviewed observations


def finite(x):
  return type(x) in (float, int) and math.isfinite(x)


@dataclass(frozen=True)
class Boundary:
  frame: int
  eof: float
  speed: float
  line_id: str
  line_kind: str
  line_m: float
  uncertainty_m: float


def projected_distance(previous, row, distance):
  return distance - .5*(row.speed+previous.speed)*(row.eof-previous.eof)


def boundary_error(row, previous=None):
  """Both replay modes require independently measured, synchronized clearances."""
  if not (type(row.line_id) is str and row.line_id.strip() and row.line_kind in ('box_near', 'car_stop')):
    return 'unknown_boundary'
  if not (type(row.frame) is int and row.frame >= 0 and finite(row.eof) and row.eof >= 0
          and finite(row.speed) and 0 <= row.speed < 65 and finite(row.line_m)
          and finite(row.uncertainty_m) and 0 <= row.uncertainty_m <= .5):
    return 'invalid_measurement'
  if previous is not None:
    dt = row.eof-previous.eof
    if row.frame <= previous.frame or not 0 < dt <= MAX_GAP:
      return 'timing'
    if (row.line_id, row.line_kind) != (previous.line_id, previous.line_kind):
      return 'boundary_changed'
    expected = projected_distance(previous, row, previous.line_m)
    if abs(row.line_m-expected) > .25 + previous.uncertainty_m + row.uncertainty_m:
      return 'range_jump'
  return None


@dataclass(frozen=True)
class RedSample(Boundary):
  stopped: bool
  verified_red: bool
  uninterrupted: bool


def audit(rows):
  """One complete reviewed red approach and hold, including any creep after the initial stop."""
  previous = since = None
  lower = upper = math.inf
  count = 0
  predicted = initial_error = None
  for row in rows:
    error = boundary_error(row, previous)
    if error or row.verified_red is not True or row.uninterrupted is not True or type(row.stopped) is not bool:
      return dict(verdict='unknown', reason=error or 'unverified')
    if previous is None:
      if row.stopped or row.speed <= .1:
        return dict(verdict='unknown', reason='incomplete_stop')
      predicted, initial_error = row.line_m, row.uncertainty_m
    else:
      predicted = projected_distance(previous, row, predicted)
      if abs(predicted-row.line_m) > .25 + initial_error + row.uncertainty_m:
        return dict(verdict='unknown', reason='range_drift')
    count += 1
    lower = min(lower, row.line_m-row.uncertainty_m)
    upper = min(upper, row.line_m+row.uncertainty_m)
    if row.stopped and row.speed <= .1:
      if since is None:
        since = row.eof
    else:
      since = None
    previous = row
  if previous is None or since is None or previous.eof-since < .6-1e-9:
    return dict(verdict='unknown', reason='incomplete_stop')
  verdict = 'clear' if lower > 0 else 'touch_or_cross' if upper <= 0 else 'unknown'
  return dict(verdict=verdict, samples=count, min_clearance_bounds_m=[lower, upper])


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('input', type=Path)
  args = parser.parse_args()
  with args.input.open(encoding='utf-8') as src:
    print(json.dumps(audit(RedSample(**json.loads(line)) for line in src), allow_nan=False))
