import math

import pytest

from openpilot.selfdrive.ui.onroad.scene_hold import CONFIRMED_HOLD, HOLD, SceneHold, covered, first_speed

DT = .05


def drive(world, *, v=9., turn=0., period=1.5, delay=.4, lenses=('road',), seconds=8., hold=None, visible=lambda t: True, measured=()):
  """world: (kind, forward, right, speed over ground). A picture every period, its result delay later and valid until .65 s after it."""
  hold, result, picture = hold or SceneHold(), [], None
  objects = [list(o) for o in world]
  for i in range(int(seconds / DT)):
    now = 100. + i * DT
    if i:
      for o in objects:
        o[1] += (o[3] - v) * DT
        c, s = math.cos(turn * DT), math.sin(turn * DT)
        o[1], o[2] = o[1] * c - o[2] * s, o[2] * c + o[1] * s
    if i % round(period / DT) == 0:
      picture = now, [(k, d, y, None) for k, d, y, _ in objects if 1 < d < 65 and visible(i * DT)]
    fresh = delay <= now - picture[0] < .65
    result.append((i * DT, [tuple(o[:3]) for o in objects],
                   hold.update(picture[1] if fresh else (), picture[0] if fresh else None, lenses if fresh else (), v, turn, now, measured)))
  return result


def test_a_vehicle_does_not_flash_between_two_pictures():
  out = drive([('car', 20., .5, 9.), ('car', 40., 3.4, 6.)])
  counts = [len(rows) for t, _, rows in out if t >= .4 + DT]
  assert set(counts) == {2}
  for t, truth, rows in out:
    if t > 2.5:  # after the second picture its speed is known
      for (_, d, y), (_, a, b, _) in zip(sorted(truth), sorted(rows), strict=True):
        assert abs(a - d) < 1.6 and abs(b - y) < .3


def test_corrections_glide_instead_of_jumping():
  out = [rows[0][1] for t, _, rows in drive([('car', 45., 3.4, 12.)]) if rows and t > .5]
  assert max(abs(b - a) for a, b in zip(out, out[1:], strict=False)) < 2.


def test_parked_cars_pass_and_are_gone():
  out = drive([('car', 30., 6., 0.)], seconds=6.)
  for t, truth, rows in out:
    if .5 < t < 3.:
      assert len(rows) == 1 and abs(rows[0][1] - truth[0][1]) < 1.6
  assert not out[-1][2]


def test_our_turn_moves_the_picture():
  out = drive([('person', 25., 0., 0.)], v=5., turn=.25, period=1.5, seconds=3.)
  assert all(abs(rows[0][2] - truth[0][2]) < .8 for t, truth, rows in out if t > .5)


@pytest.mark.parametrize('pictures,limit', [(1, HOLD), (2, CONFIRMED_HOLD)])
def test_it_ends_without_new_pictures(pictures, limit):
  hold = SceneHold()
  for i in range(140):
    now = 10. + i * DT
    k = i // 30
    fresh = k < pictures and i % 30 == 8
    rows = hold.update([('car', 20., 0., None)] if fresh else (), 10. + k * 1.5 if fresh else None, ('road',), 9., 0., now)
    if now > 10. + (pictures - 1) * 1.5 + limit:
      assert not rows
    elif i > 8 and now < 10. + (pictures - 1) * 1.5 + limit - .1:
      assert len(rows) == 1


def test_a_picture_that_covers_its_place_removes_it():
  gone = [len(rows) for t, _, rows in drive([('car', 20., 0., 9.)], visible=lambda t: t < 1.) if t > 2.]
  assert not any(gone)
  hold = SceneHold()
  hold.update([('car', 6., 4.5, None)], 10., ('wide',), 0., 0., 10.4)
  assert not covered('road', 6., 4.5)  # beside the view of the road camera: its picture says nothing
  assert hold.update((), 11., ('road',), 0., 0., 11.4) and not hold.update((), 11.5, ('wide',), 0., 0., 11.9)


@pytest.mark.parametrize('period,error', [(1.5, 0.), (1.5, .12), (.2, .12)])
def test_a_car_that_keeps_pace_on_the_motorway_stays_where_it_is(period, error):
  """Beside us at 104 km/h it ran past on the screen, with the guessed speed and with the one from two inexact pictures."""
  hold, v, seen = SceneHold(), 29., []
  for i in range(int(10 / DT)):
    now, k = 100. + i * DT, int(i * DT / period + 1e-6)
    taken = 100. + k * period
    fresh = now - taken >= .1
    d = 18. * (1 + error * (-1) ** k)
    rows = hold.update([('car', d, -3.5, None)] if fresh else (), taken if fresh else None, ('road',) if fresh else (), v, 0., now)
    seen += [row[1] for row in rows]
    assert len(rows) <= 1
  assert len(seen) > 180 and max(abs(d - 18.) for d in seen) < (.1 if not error else 7.)


def test_an_oncoming_car_is_expected_to_come():
  assert first_speed('car', -3.5, 25., math.pi) == -25. and first_speed('car', -3.5, 25., .1) == 25.
  assert first_speed('car', -3.5, 25.) == 25. and first_speed('car', -6., 25.) == 0.


def test_radar_replaces_the_estimate():
  hold = SceneHold()
  assert len(hold.update([('car', 20., 0., None)], 10., ('road',), 9., 0., 10.4, [(22., .2)])) == 1  # fresh: they are matched later
  assert not hold.update((), None, (), 9., 0., 11., [(22., .2)])
  assert hold.update((), None, (), 9., 0., 11.1, [(22., 5.)])


def test_a_pause_starts_over_and_the_same_picture_counts_once():
  hold = SceneHold()
  for i in range(5):
    assert len(hold.update([('car', 20., 0., None)], 10., ('road',), 9., 0., 10.4 + i * DT)) == 1
  assert hold.held[0].hits == 1
  assert not hold.update((), None, (), 9., 0., 13.)
  assert (first_speed('car', .5, 10.), first_speed('car', 3.5, 10.), first_speed('car', 6., 10.), first_speed('person', 0., 10.)) == (10., 5., 0., 0.)
