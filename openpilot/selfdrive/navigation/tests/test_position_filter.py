import math
import random

import pytest

from openpilot.selfdrive.navigation.position_filter import DEGREE, PositionFilter

HOME = 25.03, 121.55


def drive(seconds, *, lost=None, noise=0., scale=1., offset=0., turn=.02, jump=None):
  """A car in a wide bend at 15 m/s. Returns (error of the filter, error of the receiver) each second."""
  random.seed(4)
  f, north, east, heading, wrong, rows = PositionFilter(), 0., 0., .3, [0., 0.], []
  for i in range(int(seconds * 10)):
    now = 100 + i / 10
    heading += turn * .1
    north, east = north + 15 * math.cos(heading) * .1, east + 15 * math.sin(heading) * .1
    wrong = [w * .99 + random.gauss(0, noise * .141) for w in wrong]  # lasts for about ten seconds
    f.move(now, 15 / scale, turn + offset)
    if i % 2 == 0 and not (lost and lost[0] <= i / 10 < lost[1]):
      off = jump[2] if jump and jump[0] <= i / 10 < jump[1] else 0.
      seen = HOME[0] + (north + wrong[0] + off) / DEGREE, HOME[1] + (east + wrong[1]) / DEGREE / math.cos(math.radians(HOME[0]))
      f.see(now, seen, max(1.5, noise), heading, 15., now)
    if i % 10 == 9:
      place = f.place
      aside = (place[1] - HOME[1]) * DEGREE * math.cos(math.radians(HOME[0])) - east
      rows.append((math.hypot((place[0] - HOME[0]) * DEGREE - north, aside), math.hypot(*wrong)))
  return f, rows


def test_it_learns_the_car_and_goes_on_without_reception():
  f, rows = drive(150, lost=(120, 150), scale=1.03, offset=.003)
  assert f.state[3] == pytest.approx(1.03, abs=.01) and f.state[4] == pytest.approx(.003, abs=.001)
  assert rows[-1][0] < 8  # of 450 m; the speed alone would be 13 m off


def test_bad_reception_is_smoothed():
  rows = drive(200, noise=10.)[1][30:]
  mine, raw = (sorted(column)[len(rows) // 2] for column in zip(*rows, strict=True))
  assert mine < .7 * raw


def test_a_short_jump_is_ignored_and_a_lasting_one_believed():
  assert max(row[0] for row in drive(60, jump=(40, 44, 80.))[1][20:]) < 3
  f, rows = drive(80, jump=(40, 80, 80.))
  assert rows[43][0] < 5 and rows[-1][0] > 60


def test_it_starts_only_with_a_direction_and_stops_after_a_pause():
  f = PositionFilter()
  f.move(1., 5., 0.)
  f.see(1., HOME, 3., None, 5., 1.)
  assert not f.ready
  f.see(1., HOME, 3., .1, 5., 1.)
  assert f.ready and f.place == pytest.approx(HOME)
  f.move(9., 5., 0.)
  assert not f.ready
