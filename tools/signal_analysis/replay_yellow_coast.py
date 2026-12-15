"""Offline, fixed-input comparison of positive acceleration targets. No vehicle I/O.

One JSON object per distinct exposure in time order. See YELLOW_COAST.zh-TW.md for the
independently reviewed signal, lane and stop-line annotations required.
"""
import argparse
import json
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from tools.signal_analysis.replay_stop_boundary import MAX_GAP, boundary_error, finite, projected_distance

# Experiment parameters, not measured stopping distances or vehicle tuning.
GREEN_SPAN = .30
YELLOW_SPAN = .10
RAMP = .8  # m/s^3, applied only to the positive portion
MAX_WINDOW = 2.


@dataclass(frozen=True)
class Sample:
  frame: int
  eof: float
  now: float
  speed: float
  target: float
  eligible: bool
  color: str = 'unknown'
  head: str = ''
  confirmed_straight: bool = False
  steady: bool = False
  clear_view: bool = False
  line_m: float | None = None
  line_id: str = ''
  line_kind: str = ''
  uncertainty_m: float | None = None


def compare(samples):
  """Yield baseline, hypothetical target and reason. Unknown data never arms."""
  previous = None
  green = yellow = active = cap = None
  predicted = initial_error = None
  yellow_count = 0
  for row in samples:
    if type(row.frame) is not int or not all(finite(v) for v in (row.eof, row.now, row.speed, row.target)):
      raise ValueError('non-numeric timing or vehicle data')
    reason = 'no_transition'
    boundary = boundary_error(row, previous if green is not None else None)
    if not boundary and green is not None:
      predicted = projected_distance(previous, row, predicted)
      if abs(predicted-row.line_m) > .25 + initial_error + row.uncertainty_m:
        boundary = 'range_drift'
    target = row.target
    if (row.frame < 0 or row.eof < 0 or not 0 <= row.now-row.eof <= MAX_GAP or
        (previous and (row.frame <= previous.frame or not 0 < row.eof-previous.eof <= MAX_GAP
                       or not 0 < row.now-previous.now <= MAX_GAP))):
      reason = 'timing'
    elif row.eligible is not True or not 0 < row.speed < 65:
      reason = 'vehicle'
    elif row.color not in ('green', 'yellow'):
      reason = 'other_color'
    elif (type(row.head) is not str or not row.head.strip() or row.confirmed_straight is not True
          or row.steady is not True or row.clear_view is not True):
      reason = 'unverified'
    elif boundary:
      reason = boundary
    elif (row.line_m-row.uncertainty_m) / row.speed - (row.now-row.eof) < 3.:
      reason = 'unknown_or_near_line'
    elif row.color == 'green':
      if not previous or previous.head != row.head or previous.color != 'green' or green is None:
        green = row.eof
        predicted, initial_error = row.line_m, row.uncertainty_m
      yellow = active = cap = None
      reason = 'green'
    elif green is not None and previous and previous.head == row.head:
      if yellow is None and previous.eof-green >= GREEN_SPAN-1e-9:
        yellow = row.eof
        yellow_count = 0
      if yellow is not None:
        yellow_count += 1
        reason = 'confirming'
        if yellow_count >= 3 and row.eof-yellow >= YELLOW_SPAN-1e-9:
          if active is None:
            active, cap = row.now, max(0., previous.target)
          if row.now-active >= MAX_WINDOW:
            reason = 'window_end'
          else:
            cap = min(max(0., row.target), max(0., cap-RAMP*(row.now-previous.now)))
            target = min(row.target, cap)
            reason = 'reduced' if target < row.target else 'unchanged'
    if reason not in ('green', 'confirming', 'reduced', 'unchanged'):
      green = yellow = active = cap = None
    yield row, target, reason
    # Never move the replay clock backwards or create a new timeline from a duplicate.
    if previous is None or (row.frame > previous.frame and row.eof > previous.eof and row.now > previous.now):
      previous = row


def summary(samples):
  counts = Counter()
  first = None
  delta = 0.
  last = None
  last_target = 0.
  runs = 0
  for row, target, reason in compare(samples):
    counts[reason] += 1
    if reason in ('reduced', 'unchanged'):
      if first is None:
        first = row.frame
      if last is None:
        runs += 1
      else:
        delta += (last.target - last_target) * (row.now-last.now)
      last, last_target = row, target
    else:
      last = None
  return dict(samples=counts.total(), windows=runs, first_frame=first, counts=dict(counts),
              positive_target_integral_removed_mps=round(delta, 5))


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('input', type=Path)
  args = parser.parse_args()
  with args.input.open(encoding='utf-8') as src:
    print(json.dumps(summary(Sample(**json.loads(line)) for line in src), allow_nan=False))
