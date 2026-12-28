import math

import pytest

from openpilot.selfdrive.navd import progress as pr

LAT, LON = 25.04, 121.55


def at(north, east):
  return LAT + north / pr.DEGREE, LON + east / (pr.DEGREE * math.cos(math.radians(LAT)))


def corner():
  """400 m north, 300 m east, 200 m north again, and the arrival."""
  return pr.Progress([[at(0, 0), at(200, 0), at(400, 0)], [at(400, 0), at(400, 300)], [at(400, 300), at(600, 300)], [at(600, 300), at(600, 300)]])


def test_steps_and_distances():
  p = corner()
  assert p.total == pytest.approx(900, abs=.5) and p.step == 0
  p.update(*at(250, 4), course=2., speed=14.)
  assert p.along == pytest.approx(250, abs=1) and p.distance == pytest.approx(4, abs=.1) and p.step == 0
  p.update(*at(402, 60), course=88., speed=8.)
  assert p.step == 1 and p.in_step == pytest.approx(60, abs=1)
  p.update(*at(600, 300), course=0., speed=2.)
  assert p.step == 3 and p.total - p.along < 1
  assert p.place() == pytest.approx(at(600, 300), abs=1e-6)


def test_leaving_the_route_is_noticed_soon_and_noise_is_not_leaving():
  p = corner()
  p.update(*at(300, 0), 0., 14.)
  for east in (18, -20, 26, 10):
    p.update(*at(310, east), 0., 14.)
    assert not p.lost
  for east in (30, 40, 52):                       # turned off to the right before the corner
    p.update(*at(330, east), 90., 14.)
  assert p.lost
  p = corner()
  p.update(*at(390, 0), 0., 14.)
  p.update(*at(480, 0), 0., 14.)                  # drove straight on, 80 m beside the route
  assert not p.lost                               # or one bad position
  p.update(*at(494, 0), 0., 14.)
  assert p.lost


def test_a_route_that_begins_far_from_the_car_is_not_left_before_it_was_reached():
  p = corner()                                    # in a car park 90 m beside the first road
  for east in (-90, -92, -85, -95, -88, -60, -30, -5):
    p.update(*at(20, east), 90., 3.)
    assert not p.lost
  assert p.joined and p.along == pytest.approx(20, abs=1)
  p = corner()                                    # but driving away from it is
  for east in (-90, -100, -118, -132, -146):
    p.update(*at(20, east), 270., 14.)
  assert p.lost


def test_a_position_that_wanders_at_a_red_light_is_no_way():
  p = corner()
  p.update(*at(300, 0), 0., 14.)
  for east in (40, 70, 90, 45, 60, 80):
    p.update(*at(300, east), None, 0.)
  assert not p.lost and p.along == pytest.approx(300, abs=1)


def test_the_wrong_direction_is_noticed_and_a_stop_is_not():
  p = corner()
  p.update(*at(300, 0), 0., 14.)
  for i in range(5):
    p.update(*at(290 - 14 * i, 3), 180., 14.)
  assert p.lost
  p = corner()
  for _ in range(20):
    p.update(*at(300, 5), None, 0.)
  assert not p.lost


def test_a_shortcut_goes_on_at_the_later_part():
  p = corner()
  p.update(*at(100, 0), 0., 14.)
  p.update(*at(500, 298), 5., 14.)
  assert p.step == 2 and not p.lost and p.along == pytest.approx(800, abs=2)


def test_crossing_its_own_way_stays_in_order():
  loop = pr.Progress([[at(0, 0), at(1000, 0)], [at(1000, 0), at(1000, 200), at(500, 200), at(500, -300)]])
  loop.update(*at(500, 0), 0., 14.)
  assert loop.along == pytest.approx(500, abs=1)
  loop.along = 1880.
  loop.update(*at(500, 0), 270., 14.)
  assert loop.along == pytest.approx(1900, abs=1)


def test_a_tunnel_is_driven_on_but_not_forever():
  p = corner()
  p.update(*at(100, 0), 0., 20.)
  for _ in range(20):
    assert p.coast(20.)
  assert p.along == pytest.approx(500, abs=1) and p.step == 1
  p.update(*at(400, 130), 90., 20.)
  assert p.along == pytest.approx(530, abs=1) and p.blind == 0
  assert not p.coast(float('nan')) and not p.coast(-1.) and not p.coast(500.)
  long = pr.Progress([[at(0, 0), at(20000, 0)]])
  while long.coast(100.):
    pass
  assert long.along == pytest.approx(pr.BLIND, abs=101)


def test_no_position_beside_the_route_moves_it():
  p = corner()
  p.update(*at(200, 0), 0., 14.)
  p.update(*at(250, 45), 0., 14.)
  assert p.along == pytest.approx(200, abs=1)
  assert not p.coast(10.)                         # off the route nothing is assumed


def test_a_route_without_length():
  p = pr.Progress([[at(0, 0), at(0, 0)]])
  p.update(*at(3, 0))
  assert p.place() == at(0, 0) and p.total == 0
