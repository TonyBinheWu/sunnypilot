import pytest

from openpilot.selfdrive.ui.onroad.scene_squeeze import KEEP, PUSH, SLIM, Squeeze

OWN = 1.3, 6., .94


def settle(bodies, steps=60):
  squeeze = Squeeze()
  for _ in range(steps):
    places = squeeze.update(bodies, OWN, .05)
  return squeeze, places


def test_nobody_near_changes_nothing():
  squeeze, places = settle([(4., 3.4, 2.3, .9), (20., 0., 2.3, .9), (-9., -3.4, 2.3, .9)])
  assert places == [3.4, 0., -3.4] and abs(squeeze.side) + squeeze.slim + abs(squeeze.along) + squeeze.short < 1e-3


@pytest.mark.parametrize('side', [-1, 1])
def test_a_close_car_presses_and_bodies_stay_apart(side):
  for y in (2.4, 2., 1.7, 1.2):
    squeeze, (place,) = settle([(4., side * y, 2.3, .9)])
    assert side * squeeze.side < 0 and abs(squeeze.side) <= PUSH and 0 < squeeze.slim <= SLIM
    assert side * (place - squeeze.side) >= OWN[2] * (1 - squeeze.slim) + .9 + KEEP - 1e-6
    assert side * place >= y - 1e-9


def test_between_two_it_gets_slim_and_stays_in_the_middle():
  squeeze, _ = settle([(4., 1.9, 2.3, .9), (4., -1.9, 2.3, .9)])
  assert abs(squeeze.side) < 1e-6 and squeeze.slim > .04


def test_close_ahead_and_behind():
  ahead, _ = settle([(8.6, 0., 2.3, .9)])
  behind, _ = settle([(-1.3, 0., 2.3, .9)])
  assert ahead.along < -.1 and behind.along > .1 and ahead.short > 0


def test_it_moves_softly():
  squeeze, last = Squeeze(), 0.
  for i in range(80):
    squeeze.update([(4., max(1.7, 3.4 - .05 * i), 2.3, .9)] if i < 50 else [], OWN, .05)
    assert abs(squeeze.side - last) < .09
    last = squeeze.side
  assert abs(last) < .01
