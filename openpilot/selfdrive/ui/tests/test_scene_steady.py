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
  assert shown[-1][0][1:3] == pytest.approx((5.6, -4.8), abs=.08)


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

def judged(rows, speed, seconds=3., turn=0., cause=None):
  steady = SteadyActors()
  for i in range(round(seconds * 20)):
    steady.update(rows(i / 20), 1. + i / 20, speed, turn, lambda d: 0., cause)
  return {o.kind: o for o in steady.shown}


@pytest.mark.parametrize('speed', [3., 14., 28.])
def test_parked_cars_are_told_from_moving_ones(speed):
  far = 10 + 3 * speed  # it comes near while we drive
  held = judged(lambda t: [('van', far - speed * t, 4.6, None), ('car', 20., -3.4, None)], speed)
  assert held['van'].still == 1. and held['van'].line < .1 and held['van'].mark == 0.
  assert held['car'].still == 0. and held['car'].went and held['car'].way == pytest.approx(0., abs=.1) and held['car'].line > 2.


def test_waiting_like_us_or_in_our_way_is_not_parked():
  assert judged(lambda t: [('car', 9., 3.4, None)], 0.)['car'].still == 0.            # beside us at the light
  assert judged(lambda t: [('car', 40. - 8 * t, .3, None)], 8.)['car'].still == 0.    # the end of a queue ahead


def test_a_turn_of_ours_moves_nobody():
  from math import cos, sin
  turn, speed, still = .3, 4., (14., 5.)
  def place(t):  # a parked car, seen from ours on its circle
    x, y = 3. + speed / turn * sin(turn * t) - 3 * cos(turn * t), speed / turn * (1 - cos(turn * t)) - 3 * sin(turn * t)
    a, b, c, s = still[0] - x, still[1] + y, cos(turn * t), sin(turn * t)
    return a * c - b * s, a * s + b * c
  assert not judged(lambda t: [('car', *place(t), None)], speed, 2.5, turn)['car'].went


def test_who_crosses_and_whom_we_brake_for_is_marked():
  held = judged(lambda t: [('truck', 18., 11. - 4 * t, None), ('van', 30., 3.4, None), ('car', 25., 0., None)], 0., 1.8)
  assert held['truck'].mark == 1. and held['truck'].way == pytest.approx(-1.57, abs=.1) and held['truck'].line > 2. and held['van'].mark == 0.
  held = judged(lambda t: [('car', 25., 0., None), ('van', 25., 3.4, None)], 10., cause=(25.5, .1))
  assert held['car'].mark == 1. and held['van'].mark == 0.
  away = judged(lambda t: [('truck', 18., 4. + 4 * t, None)], 0., 1.8)  # leaves our way
  assert away['truck'].mark == 0.


def shown_with(rows, seconds=3., steady=None, start=1.):
  steady = steady or SteadyActors()
  return [[row for row in steady.update(rows(i / 20), start + i / 20) if row[4] > .3] for i in range(round(seconds * 20))]


def test_every_reflection_of_a_car_is_one_car():
  # The rear, the axle and a corner radar's own idea of the same car, coming and going
  def rows(t):
    i = round(t * 20)
    return [('car', d, y, None, 'radar') for k, (d, y) in enumerate(((20., 0.), (21.6, .4), (23.8, -.5))) if (i + k) % 5]
  seen = shown_with(rows)
  assert all(len(frame) == 1 for frame in seen[10:])
  assert max(abs(a[0][1] - b[0][1]) for a, b in zip(seen[45:], seen[46:], strict=False)) < .1


@pytest.mark.parametrize('estimate', [17., 23.5, 25.])
def test_the_camera_adds_a_class_but_no_second_car(estimate):
  seen = shown_with(lambda t: [('car', 20., 0., None, 'radar'), ('truck', estimate, .3, None, 'camera')])
  assert all(len(frame) == 1 for frame in seen[10:]) and seen[-1][0][0] == 'truck' and seen[-1][0][1] == pytest.approx(20., abs=.1)


def test_real_neighbours_stay():
  queue = [('car', 8., 0., None, 'radar'), ('car', 14., .2, None, 'camera'), ('car', 8.5, 3.3, None, 'radar'), ('motorcycle', 9., 1.6, None, 'camera')]
  parked = [('car', 10. + 2.6 * i, 6.5, None, 'camera') for i in range(4)]  # side by side at the roadside
  assert all(len(frame) == 8 for frame in shown_with(lambda t: queue + parked)[20:])


def test_two_that_turn_out_to_be_one_become_one():
  seen = shown_with(lambda t: [('car', 30., 0., None, 'radar'), ('car', max(31.5, 52. - 12 * t), 0., None, 'camera'), ('car', 12., -3.5, None, 'radar')], 3.)
  assert len(seen[10]) == 3 and all(len(frame) == 2 for frame in seen[40:])


def test_the_near_end_of_a_long_vehicle_counts():
  steady = SteadyActors()
  shown_with(lambda t: [('truck', 26., 0., None, 'both')], 1., steady)
  seen = shown_with(lambda t: [('truck', 26., 0., None, 'both'), ('car', 22.5, .2, None, 'radar')], 2., steady, 2.)
  assert all(len(frame) == 1 for frame in seen) and seen[-1][0][1] == pytest.approx(22.5, abs=.2)


def way(steady, rows, start, seconds, speed=lambda now: 15., rate=20):
  shown = []
  for i in range(round(seconds * rate)):
    now = start + i / rate
    steady.update(rows(now), now, speed(now), 0.)
    shown.append([(o.kind, round(o.shown_d, 1), round(o.shown_y, 1), id(o)) for o in steady.shown])
  return shown


def test_a_vehicle_behind_another_one_is_remembered_until_we_could_see_it():
  near, far = ('car', 15., 0., None, 'both'), ('truck', 40., .3, None, 'both')
  steady = SteadyActors()
  number = way(steady, lambda now: [near, far], 0., 2.)[-1][1][3]
  hidden = way(steady, lambda now: [near], 2., 3.)
  assert all(any(row[0] == 'truck' and abs(row[1] - 40.) < 1. for row in rows) for rows in hidden)
  again = way(steady, lambda now: [near, ('car', 41., .3, None, 'radar')], 5., .5)
  assert all(len(rows) == 2 for rows in again) and any(row[3] == number and row[0] == 'truck' for row in again[-1])
  # The nearer one moves over: nothing is there, so it goes
  steady = SteadyActors()
  way(steady, lambda now: [near, far], 0., 2.)
  way(steady, lambda now: [near], 2., 1.5)
  assert len(way(steady, lambda now: [('car', 15., 3.4, None, 'both')], 3.5, 1.7)[-1]) == 1
  assert len(way(SteadyActors(), lambda now: [near], 0., 6.)[-1]) == 1


def test_beside_us_between_the_sensors_it_stays_the_same_vehicle():
  steady = SteadyActors()
  start = way(steady, lambda now: [('motorcycle', 14. - 5. * now, 3., None, 'both')], 0., 2.)[-1][0]
  gap = way(steady, lambda now: [], 2., 1.8)
  assert all(len(rows) == 1 and rows[0][3] == start[3] for rows in gap) and gap[-1][0][1] < -3.
  after = way(steady, lambda now: [('car', 14. - 5. * now, 3.1, None, 'radar')], 3.8, .5)
  assert all(len(rows) == 1 and rows[0][3] == start[3] and rows[0][0] == 'motorcycle' for rows in after)


def test_what_is_remembered_keeps_its_own_speed_when_we_brake():
  steady = SteadyActors()
  rows = lambda now: [('car', 15., 0., None, 'both'), ('car', 45., 0., None, 'both')]
  way(steady, rows, 0., 2.)
  shown = way(steady, lambda now: rows(now)[:1], 2., 2., speed=lambda now: 15. - 4. * (now - 2.))
  assert max(row[1] for row in shown[-1]) == pytest.approx(45. + 4. * 1.95 ** 2 / 2, abs=1.5)


def test_one_that_comes_back_where_it_was_expected_is_known():
  steady = SteadyActors()
  before = way(steady, lambda now: [('bus', 60., 3.4, None, 'both')], 0., 2.)[-1][0]
  gone = way(steady, lambda now: [], 2., 2.5)
  assert not gone[-1] and not steady.busy
  back = way(steady, lambda now: [('car', 61., 3.3, None, 'radar')], 4.5, .5)
  assert back[-1][0][3] == before[3] and back[-1][0][0] == 'bus'
  way(steady, lambda now: [], 5., 6.)
  assert not steady.held  # nothing is remembered for ever


def test_a_rider_stays_a_rider():
  steady = SteadyActors()
  seen = way(steady, lambda now: [('motorcycle', 12., 2., None, 'camera')], 0., 2.)
  assert seen[-1][0][0] == 'motorcycle'
  seen = way(steady, lambda now: [('person', 12., 2., None, 'camera')], 2., 3.)  # it keeps driving with us
  assert {row[0] for rows in seen for row in rows} == {'motorcycle'}
  standing = way(SteadyActors(), lambda now: [('person', 40. - 15. * now, 4., None, 'camera')], 0., 2.)
  assert {row[0] for rows in standing for row in rows} == {'person'}  # one who stands at the roadside


def test_what_was_seen_for_a_moment_does_not_run_past_us():
  steady = SteadyActors()
  places = []
  for i in range(50):
    now = i / 20
    rows = steady.update([('car', 25. - 29 * now, -3.5, None)] if now < .3 else [], now, 29.)
    places += [row[1] for row in rows]
  assert len(places) > 20 and min(places) > 6.
