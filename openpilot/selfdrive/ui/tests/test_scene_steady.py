"""Objects of the 3D scene neither flash nor change their shape."""
import pytest

from openpilot.selfdrive.ui.onroad.scene_steady import HOLD, SteadyActors


def drive(steady, rows, start, seconds, rate=20):
  shown = []
  for i in range(round(seconds * rate)):
    now = start + i / rate
    shown.append(steady.update(rows(i, now), now))
  return shown


def test_a_target_with_gaps_stays_and_moves_evenly():
  steady = SteadyActors()
  shown = drive(steady, lambda i, now: [('car', 30. - 2 * now, 3., None)] if i % 7 < 3 else [], 0., 6.)
  settled = shown[20:]
  assert all(len(rows) == 1 and rows[0][4] == 1. for rows in settled)
  steps = [a[0][1] - b[0][1] for a, b in zip(settled, settled[1:], strict=False)]
  assert max(steps) < .4 and min(steps) > -.15
  gone = drive(steady, lambda i, now: [], 6., 2.)
  assert gone[2] and not gone[-1]
  fading = [rows[0][4] for rows in gone if rows]
  assert fading == sorted(fading, reverse=True) and len(fading) >= HOLD * 20


def test_one_picture_does_not_change_the_kind():
  steady = SteadyActors()
  shown = drive(steady, lambda i, now: [('truck' if i % 6 == 5 else 'car', 20., 0., None)], 0., 3.)
  assert {row[0] for rows in shown for row in rows} == {'car'}
  shown = drive(steady, lambda i, now: [('truck', 20., 0., None)], 3., 2.)
  assert shown[-1][0][0] == 'truck' and len(shown[-1]) == 1
  shown = drive(steady, lambda i, now: [('truck' if i % 6 == 5 else 'car', 20., 0., None)], 5., 3.)
  assert [rows[0][0] for rows in shown].count('truck') < 40 and shown[-1][0][0] == 'car'  # a wrong start is corrected


def test_a_successor_is_not_drawn_twice_and_two_cars_stay_two():
  steady = SteadyActors()
  drive(steady, lambda i, now: [('car', 20., 0., None), ('car', 20., 3.4, None)], 0., 1.)
  shown = drive(steady, lambda i, now: [('person', 22., 8., None), ('car', 21., .3, None), ('car', 20.4, 3.4, None)], 1., 1.)
  assert all(len([row for row in rows if row[0] == 'car']) == 2 for rows in shown)


def test_another_sensor_takes_over_without_a_gap():
  steady = SteadyActors()
  drive(steady, lambda i, now: [('car', 9., -3.6, None)], 0., 1.)
  shown = drive(steady, lambda i, now: [('car', 5.6, -4.8, None)], 1., 1.)
  assert all(len(rows) == 1 and rows[0][4] == 1. for rows in shown)
  assert max(abs(a[0][1] - b[0][1]) for a, b in zip(shown, shown[1:], strict=False)) < 1.2
  assert shown[-1][0][1:3] == pytest.approx((5.6, -4.8), abs=.05)


def test_a_short_wrong_detection_far_away_is_never_shown():
  steady = SteadyActors()
  steady.update([], 0.)
  shown = drive(steady, lambda i, now: [('car', 60., 0., None)] if i == 2 else [], .05, 2.)
  assert sum(row[4] for rows in shown for row in rows) == 0
  assert drive(steady, lambda i, now: [('car', 8., 0., None)], 3., .3)[-1][0][4] == 1.  # close ones at once


def test_heading_turns_the_short_way():
  steady = SteadyActors()
  steady.update([('car', 10., 0., 3.1)], 0.)
  rows = drive(steady, lambda i, now: [('car', 10., 0., -3.1)], .05, 1.)
  assert all(abs(row[0][3]) > 3. for row in rows) and rows[-1][0][3] == pytest.approx(-3.1, abs=.02)
  steady.update([], 9.)  # another drive
  assert not steady.held
