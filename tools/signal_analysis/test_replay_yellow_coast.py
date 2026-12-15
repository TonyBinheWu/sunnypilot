from dataclasses import replace

import pytest

from tools.signal_analysis.replay_yellow_coast import Sample, compare, summary


def frames():
  return [Sample(i, i*.05, i*.05+.04, 10., .8, True, 'green' if i < 10 else 'yellow',
                 'main', True, True, True, 70.-i*.5, 'a', 'box_near', .1) for i in range(40)]


def test_positive_ramp_and_no_restart_after_cap():
  rows = frames()
  values = list(compare(rows))
  assert summary(rows)['first_frame'] == 12
  assert all(out == row.target for row, out, _ in values[:12])
  assert values[12][1] == pytest.approx(.76)
  assert all(0 <= out <= row.target for row, out, _ in values)
  assert values[-1][1] == 0.
  assert summary(rows)['positive_target_integral_removed_mps'] > 0
  rows[16] = replace(rows[16], target=-1.5)
  result = list(compare(rows))
  assert result[16][1] == -1.5 and result[17][1] == 0.


@pytest.mark.parametrize('change', [
  {'frame': 10}, {'eof': .5}, {'now': .7}, {'now': .50}, {'head': 'other'}, {'head': ''},
  {'color': 'green'}, {'color': 'red'}, {'color': 'mixed'}, {'color': 'unknown'},
  {'steady': False}, {'confirmed_straight': False}, {'clear_view': False},
  {'line_m': 29.}, {'line_m': None}, {'line_m': float('nan')}, {'line_m': -1.},
  {'line_kind': 'box_far'}, {'line_kind': 'car_stop'}, {'line_id': 'another'}, {'line_m': 68.5},
  {'uncertainty_m': None}, {'uncertainty_m': -.1}, {'uncertainty_m': float('inf')},
  {'eligible': False}, {'eligible': 1}, {'speed': 0.},
])
def test_invalid_confirmation_cancels_until_next_green(change):
  rows = frames()
  rows[11] = replace(rows[11], **change)
  assert summary(rows)['windows'] == 0


def test_yellow_only_and_short_green():
  assert summary(frames()[10:])['windows'] == 0
  assert summary(frames()[6:])['windows'] == 0


def test_driver_or_conflict_ends_comparison_immediately():
  for change in ({'eligible': False}, {'color': 'red'}, {'color': 'unknown'}, {'head': 'other'}, {'line_m': 10.}):
    rows = frames()
    rows[18] = replace(rows[18], **change)
    assert all(v == r.target for r, v, _ in list(compare(rows))[18:])


def test_braking_unchanged_and_bad_measurement_rejected():
  rows = [replace(r, target=-.3) for r in frames()]
  assert summary(rows)['windows'] == 1
  assert all(v == -.3 for _, v, _ in compare(rows))
  with pytest.raises(ValueError):
    summary([replace(rows[0], target=float('nan'))])


def test_long_yellow_does_not_extend_window():
  rows = frames()
  rows = [replace(r, line_m=r.line_m+30.) for r in rows]
  rows.extend(replace(rows[-1], frame=i, eof=i*.05, now=i*.05+.04, line_m=100.-i*.5) for i in range(40, 100))
  assert summary(rows)['windows'] == 1
  assert list(compare(rows))[-1][1] == .8


def test_synthetic_lamps_through_existing_pixel_classifier():
  import cv2
  import numpy as np
  from openpilot.selfdrive.ui.onroad.scene_signals import lamp_sample
  rows = frames()
  for i, row in enumerate(rows):
    frame = np.zeros((60, 100, 3), np.uint8)
    green = row.color == 'green'
    cv2.circle(frame, (70 if green else 50, 30), 6, (20, 240, 15) if green else (5, 195, 255), -1)
    color, _ = lamp_sample(frame, (.2, .25, .6, .5))
    assert color == row.color
    rows[i] = replace(row, color=color)
  assert summary(rows)['first_frame'] == 12


def test_two_yellow_samples_cannot_qualify_even_if_time_passed():
  rows = frames()
  assert summary(rows[:11] + rows[12:13])['windows'] == 0


def test_duplicate_during_coast_cannot_rearm_without_green():
  rows = frames()
  rows.insert(15, rows[14])
  assert list(compare(rows))[15][2] == 'timing'
  assert all(x == row.target for row, x, _ in list(compare(rows))[15:])


@pytest.mark.parametrize(('clearance', 'windows'), [(30.45, 0), (30.55, 1)])
def test_age_and_uncertainty_at_confirmation(clearance, windows):
  rows = [replace(r, line_m=clearance+(12-r.frame)*.5) for r in frames()[:13]]
  assert summary(rows)['windows'] == windows


def test_cumulative_distance_drift():
  rows = [replace(r, line_m=r.line_m+.05*r.frame) for r in frames()]
  result = summary(rows)
  assert result['counts']['range_drift'] > 0 and result['windows'] == 0
