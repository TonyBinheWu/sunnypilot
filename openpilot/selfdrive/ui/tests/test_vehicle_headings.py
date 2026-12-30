"""Directions of the surrounding vehicles from the way they have driven."""
from math import atan2, cos, degrees, pi, radians, sin

import numpy as np
import pytest

from opendbc.car.moving_contacts import STEER_TO_CURVE
from openpilot.selfdrive.ui.onroad.reality_scene import draw_detected
from openpilot.selfdrive.ui.vehicle_headings import AXLE, Headings


class Road:
  """Ground truth. Our car and one other, headings to the left in rad."""
  def __init__(self, rate=20., noise=0., other=(20., 0., 0.)):
    self.dt, self.noise, self.random = 1 / rate, noise, np.random.default_rng(3)
    self.ego = [0., 0., 0.]
    self.x, self.y, self.yaw = other[0] + AXLE, other[1], other[2]
    self.now, self.headings, self.key = 10., Headings(), ('frontRadar', 7)

  @staticmethod
  def move(place, speed, turn, dt):
    middle = place[2] + turn * dt / 2
    return [place[0] + speed * dt * cos(middle), place[1] + speed * dt * sin(middle), place[2] + turn * dt]

  def run(self, seconds, speed=6., turn=0., other_speed=6., other_turn=0., path=None):
    for _ in range(round(seconds / self.dt)):
      self.now += self.dt
      self.ego = self.move(self.ego, speed, turn, self.dt)
      self.x, self.y, self.yaw = self.move((self.x, self.y, self.yaw), other_speed, other_turn, self.dt)
      dx, dy, (s, c) = self.x - self.ego[0], self.y - self.ego[1], (sin(self.ego[2]), cos(self.ego[2]))
      self.d, self.right = dx * c + dy * s - AXLE + self.random.normal(0, self.noise), -(dy * c - dx * s) + self.random.normal(0, self.noise)
      steering = turn / (speed * STEER_TO_CURVE) if speed else 0.
      along = other_speed * cos(self.yaw - self.ego[2])
      self.headings.update([(self.key, self.d, self.right, along)], speed, steering, self.now, path)
    return self.shown()

  def shown(self):
    angle = self.headings.at(self.d, self.right)
    return None if angle is None else degrees(angle)

  def truth(self):
    return degrees(atan2(sin(self.ego[2] - self.yaw), cos(self.ego[2] - self.yaw)))


@pytest.mark.parametrize('rate', [20., 5.])  # the device's own screen and the cockpit app
@pytest.mark.parametrize('side', [-1, 1])
def test_a_car_turning_at_a_junction_points_where_it_drives(rate, side):
  road = Road(rate)
  assert abs(road.run(2.)) < 1
  road.run(3., other_turn=side * radians(25))
  road.run(1.)
  assert road.truth() == pytest.approx(-side * 75, abs=1)
  assert road.shown() == pytest.approx(road.truth(), abs=12)


def test_a_waiting_car_keeps_its_direction_while_we_turn():
  road = Road(other=(18., 0., 0.))
  road.run(2.)
  road.run(3., speed=5., turn=radians(20), other_speed=0.)
  assert road.truth() == pytest.approx(60, abs=1)
  assert road.shown() == pytest.approx(60, abs=6)


def test_crossing_and_oncoming_traffic():
  crossing = Road(other=(25., -12., pi / 2))
  crossing.run(2., speed=0.)
  assert crossing.shown() == pytest.approx(-90, abs=5)
  oncoming = Road(other=(60., 3.5, pi))
  oncoming.run(2., other_speed=10.)
  assert abs(oncoming.shown()) == pytest.approx(180, abs=5)


def test_noise_on_a_straight_road_does_not_shake_the_cars():
  road, seen = Road(noise=.12, other=(30., -3.3, 0.)), []
  road.run(2., speed=15., other_speed=15.)
  for _ in range(100):
    seen.append(road.run(.05, speed=15., other_speed=15.))
  assert max(map(abs, seen)) < 4


def test_a_vehicle_not_seen_driving_follows_the_road_or_stays_unknown():
  forward = np.arange(0., 60., 2.)
  path = forward, forward ** 2 / 200  # to the right
  road = Road(other=(20., -2., 0.))
  assert 5 < road.run(1.5, speed=0., other_speed=0., path=path) < 14
  assert Road(other=(20., -2., 0.)).run(1., speed=0., other_speed=0.) is None


def test_a_reused_number_starts_anew_and_lost_vehicles_are_forgotten():
  road = Road()
  road.run(2., other_turn=radians(30))
  assert abs(road.shown()) > 30
  road.x, road.y, road.yaw = road.ego[0] + 40, road.ego[1] + 3, road.ego[2]
  assert road.run(.05, other_speed=0.) is None
  road.now += 1.5
  road.run(.05, other_speed=0.)
  assert len(road.headings.tracks) == 1 and road.headings.x == 0


def test_the_body_turns_without_claiming_a_measured_motion():
  def faces(**options):
    found = []
    draw_detected(lambda layer, points, color: found.append([tuple(p) for p in points]), 'car', 20., 2., options.pop('heading', None), 1., -8.,
                  volume=True, **options)
    return found
  straight, turned, moving = faces(), faces(pose=pi / 2), faces(heading=pi / 2)
  assert len(straight) == len(turned) < len(moving)  # no arrow on top
  spread = lambda shape: max(x for face in shape for x, _, _ in face) - min(x for face in shape for x, _, _ in face)  # noqa: E731
  assert spread(turned) > 1.5 * spread(straight)


@pytest.mark.parametrize('rate', [20., 5.])
def test_oncoming_traffic_faces_us_from_the_start_and_never_spins(rate):
  road = Road(rate, noise=.15, other=(70., 4., pi))
  for i in range(round(5 * rate)):
    shown = road.run(1 / rate, speed=6., other_speed=7.)
    if shown is not None:
      assert abs(shown) > 150, i


def test_a_return_that_moves_on_to_an_oncoming_vehicle_is_not_turned():
  road = Road(other=(30., 3., 0.))
  assert abs(road.run(2.)) < 5
  road.x, road.y, road.yaw = road.x + .5, road.y, pi  # the radar goes on with the same number
  for _ in range(40):
    shown = road.run(.05, other_speed=8.)
    assert abs(shown) < 10 or abs(shown) > 150


def test_a_way_that_does_not_fit_the_measured_speed_is_no_direction():
  headings = Headings()
  for i in range(40):  # drives ahead of us
    headings.update([(('frontRadar', 3), 30., 4., 6.)], 6., 0., 10. + i * .05)
  before = headings.rows[0][2]
  for i in range(1, 20):  # its number slides over to other returns, the measured speed stays
    headings.update([(('frontRadar', 3), 30. - .7 * i, 4. + .7 * i, 6.)], 6., 0., 11.95 + i * .05)
    assert all(abs(row[2]) < radians(10) for row in headings.rows)
  assert abs(before) < radians(10)
