import math

import numpy as np
import pytest

from openpilot.selfdrive.navigation.position_filter import DEGREE, PositionFilter
from openpilot.selfdrive.navigation.road_match import beside


def road(east, half=4., heading=0., length=200.):
  n, e = math.cos(heading) * length, math.sin(heading) * length
  return [-n, east - e, n, east + e, half]


def test_the_road_that_runs_our_way():
  lines = np.array([road(0.)])
  assert beside(lines, 0., 1., 0.) == 0. and beside(lines, 0., 8., 0.) == pytest.approx(-(8 - 2.67))
  assert beside(lines, 0., 8., math.pi) == pytest.approx(8 - 2.67)
  assert beside(lines, 0., 8., math.pi / 2) is None and beside(lines, 0., 40., 0.) is None and beside(lines[:0], 0., 0., 0.) is None


def test_two_roads_side_by_side_are_not_guessed():
  assert beside(np.array([road(0.), road(14.)]), 0., 7., 0.) is None
  assert beside(np.array([road(0.), road(30.)]), 0., 5., 0.) == pytest.approx(-(5 - 2.67))


def test_the_other_carriageway_is_not_ours():
  lines = np.array([[*road(-6., 5.), -1], [*road(8., 5.), 1]])
  assert beside(lines, 0., 0., 0.) == pytest.approx(8 - 3.67) and beside(lines, 0., 2., math.pi) == pytest.approx(8 - 3.67)
  both = np.array([[*road(0., 5.), 0]])  # one road for both directions, we drive on its right half
  assert beside(both, 0., -2., 0.) == pytest.approx(2.) and beside(both, 0., 2., 0.) == 0.


def drive(stands=False, roads=False):
  """Straight north with 10 m/s, or standing, while the receiver wanders 6 m to the east."""
  f, off = PositionFilter(), []
  for i in range(1200):
    now, speed = i * .1, 0. if stands and i > 300 else 10.
    way = min(i, 300) if stands else i
    f.move(now, speed, 0.)
    east = 0. if i < 200 else min(6., (i - 200) * .05)
    f.see(now, (25. + way * 1. / DEGREE, 121. + east / (DEGREE * math.cos(math.radians(25.)))), 4., 0. if speed else None, speed, now)
    place = (f.place[1] - 121.) * DEGREE * math.cos(math.radians(25.))
    if roads and i % 5 == 0 and (aside := beside(np.array([road(0., 3.)]), 0., place, f.heading)) is not None:
      f.see_road(aside)
    off.append(place)
  return off


def test_a_standing_car_does_not_wander_on_the_map():
  off = drive(stands=True)
  assert max(off[310:]) - min(off[310:]) < .02


def test_the_road_holds_against_a_receiver_that_wanders():
  assert drive()[-1] > 4. and drive(roads=True)[-1] < 3.3


def test_a_car_that_was_carried_away_is_found_again():
  f = PositionFilter()
  for i in range(300):
    f.move(i * .1, 0. if i else 1., 0.)
    f.see(i * .1, (25. + (100. if i > 50 else 0.) / DEGREE, 121.), 3., 0., 0. if i else 1., i * .1)
  assert abs((f.place[0] - 25.) * DEGREE - 100.) < 10.
