import math
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib.desire_lib import lane_guard as lg

FINE = dict.fromkeys(lg.FAULTS, False)


def point(d, y, v, motion='ahead', measured=True):
  return NS(dRel=d, yRel=y, vRel=v, motion=motion, measured=measured)


def tracks(*points, **errors):
  return NS(behind=list(points), errors=NS(**{**FINE, **errors}))


def test_distance_grows_with_speed_and_with_how_fast_it_comes():
  assert lg.needed(0., 25.) == 25. and lg.needed(-10., 5.) == lg.CLOSEST
  assert lg.needed(60 / 3.6, 110 / 3.6) == pytest.approx(100., abs=1.)


@pytest.mark.parametrize('d,y,v,sides', [
  (-12., 3.3, 0., (True, False)), (-12., -3.3, 0., (False, True)),   # beside our tail, the radar counts to the left
  (-60., -3.4, 14., (False, True)), (-60., -3.4, 0., (False, False)),  # fast from behind, and one that keeps its distance
  (-5., 3.3, -8., (True, False)), (-30., 0., 10., (False, False)),   # we pass it, and one right behind us
  (-30., 9., 10., (False, False)),                                   # two lanes away
])
def test_who_counts(d, y, v, sides):
  assert tuple(row is not None for row in lg.coming([point(d, y, v)], 25., 0.)) == sides


def test_what_never_counts():
  for other in (point(-12, 3.3, -25., 'stands'), point(-12, 3.3, -40., 'oncoming'), point(-12, 3.3, 0., measured=False), point(math.nan, 3.3, 0.)):
    assert lg.coming([other], 25., 0.) == [None, None]


def test_the_most_urgent_one_and_its_time():
  left, _ = lg.coming([point(-60, 3.4, 14.), point(-46.9, 3.4, 10.)], 25., 0.)
  assert left[0] == pytest.approx((60 - lg.CARS) / 14) and left[2] == 14.


def test_guard_needs_two_reports_and_holds_a_moment():
  guard, near = lg.RearGuard(), tracks(point(-20, -3.3, 5.))
  guard.update(near, 1., 25., 0., 1.)
  assert guard.right is None
  guard.update(near, 1.1, 25., 0., 1.1)
  assert guard.right is not None and guard.left is None
  guard.update(tracks(), 1.5, 25., 0., 1.5)
  assert guard.right is not None
  guard.update(tracks(), 1.9, 25., 0., 1.9)
  assert guard.right is None


@pytest.mark.parametrize('data,stamp', [(None, 2.), (tracks(point(-12, 3.3, 0.), canError=True), 2.), (tracks(point(-12, 3.3, 0.)), 1.)])
def test_without_the_radar_nothing_more_is_held_back(data, stamp):
  guard = lg.RearGuard()
  for i in range(5):
    guard.update(data, stamp + i * .1, 25., 0., 2. + i * .1)
  assert guard.left is None and guard.right is None


def watch(*parts):
  """parts: (code, seconds). Returns the watch and the time at its end."""
  line, now = lg.LineWatch(), 0.
  for code, seconds in parts:
    for _ in range(round(seconds * 20)):
      now += .05
      line.update(code, now)
  return line, now


@pytest.mark.parametrize('parts,why', [
  ([(10, 2)], ''), ([(10, .3)], 'unclear'), ([(11, .1)], 'solid'), ([(14, 2)], 'double'), ([(15, 5)], ''), ([(15, 2)], 'unclear'),
  ([(20, 3)], 'yellow'), ([(24, 3)], 'yellow'), ([(18, 1)], 'solid'), ([(2, 1)], 'unclear'), ([(0, 1)], 'unclear'), ([], 'unclear'),
  ([(10, 5), (20, .9), (10, .1)], ''),                      # white lines are called yellow for a moment
  ([(10, 5), (11, .05)], 'solid'), ([(11, 5), (10, 1.9)], 'solid'), ([(11, 5), (15, 1.4), (10, 1.)], 'solid'),
  ([(11, 5), (10, 4.2)], ''), ([(10, 5), (12, .2)], ''), ([(10, 5), (12, 1)], 'unclear'),
])
def test_line_reasons(parts, why):
  line, now = watch(*parts)
  assert line.reason(now) == why


def test_shorter_distances_only_in_a_jam():
  assert lg.needed(0., 30 / 3.6, True) == lg.needed(0., 30 / 3.6) and lg.needed(0., 15 / 3.6, True) == pytest.approx(4.5) and lg.needed(0., 15 / 3.6) == lg.CLOSEST
  assert lg.needed(2., 15 / 3.6, True) > 7. and 4.5 < lg.needed(0., 22 / 3.6, True) < 8.


def test_an_exit_lane_opens():
  def opens(*parts):
    line, now = lg.LineWatch(), 0.
    for code, seconds, exits in parts:
      for _ in range(round(seconds * 20)):
        now += .05
        line.update(code, now, exits)
    return line.reason(now) == ''
  solid = (11, 5, True)
  assert opens(solid, (10, .8, True)) and not opens(solid, (10, .5, True)) and not opens(solid, (10, .8, False))
  assert opens(solid, (10, .8, True), (12, 2.5, True)) and not opens(solid, (10, .8, True), (12, 3.5, True))  # undecided about its dashes
  assert not opens(solid, (10, .8, True), (11, .05, True)) and not opens(solid, (15, 1, True)) and not opens((21, 5, True), (20, 1, True))


def test_room_for_an_exit_lane():
  def room(edge, line=1.7, std=.3, probs=(1., 1., 1., .0), **more):
    near = lambda y: NS(y=[y])  # noqa: E731
    return lg.exit_room(NS(laneLines=[near(-5.2), near(-1.7), near(line), near(5.)], laneLineProbs=probs,
                           roadEdges=[near(-3.), near(edge)], roadEdgeStds=[.2, std]), **more)
  assert room(5.8) == [True, True] and room(5.2)[1] is False and room(5.8, std=.8)[1] is False
  assert room(5.2, probs=(0., 1., 1., .9)) == [False, True] and lg.exit_room(NS()) == [False, False]
  # Out of a lane that ends the far edge of the main road is enough, as seen in an EV6 on 2027-01-02: 11 m away, give or take 4
  assert room(12.7, std=4.5)[1] is False and room(12.7, std=4.5, ends=True)[1] is True
  assert room(5.4, std=.8, ends=True)[1] is False and room(8., std=3., ends=True)[1] is False and room(5.8, ends=True)[1] is True


def test_line_code_for_the_screens():
  assert watch((10, 5), (20, .5))[0].code == 10 and watch((24, 3))[0].code == 24 and watch((11, 2), (10, 1))[0].code == 11
  assert watch((2, 1))[0].code == 0


def test_marks_need_fresh_reports():
  marks, car = lg.LaneMarks(), NS(laneLineInfoMonoTime=0, leftLaneLine=0, rightLaneLine=0)
  marks.update(car, 1.)
  assert not marks.known
  for i in range(40):
    marks.update(NS(laneLineInfoMonoTime=int((1 + i * .05) * 1e9), leftLaneLine=10, rightLaneLine=11), 1 + i * .05)
  assert marks.known and marks.left.reason(2.95) == '' and marks.right.reason(2.95) == 'solid'
  marks.update(NS(laneLineInfoMonoTime=int(1e9), leftLaneLine=10, rightLaneLine=10), 3.)
  assert marks.left.reason(3.) == 'unclear' and marks.known
