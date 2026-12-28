"""A recognized traffic light stays on the screen."""
import pytest

from openpilot.selfdrive.ui.onroad.scene_signals import SignalDirection
from openpilot.selfdrive.ui.signal_hold import LampMemory, SignalHold

RED = (40., 1., 5., True, 'red', .15)


def run(memory, start, seconds, **values):
  shown = []
  for i in range(round(seconds * 20)):
    shown.append(memory.update(start + i * .05, **values))
  return shown


def test_red_survives_missed_pictures_and_ends():
  lamp = LampMemory()
  shown = [lamp.update(i * .05, planner=1 if i % 20 == 0 else 0) for i in range(200)]
  assert set(shown) == {'red'}
  after = run(lamp, 10., 6.)
  assert after[60] == 'red' and after[-1] is None
  lamp.update(20., seen='red', moving=False)
  assert run(lamp, 20.05, 9., moving=False)[-1] == 'red'
  assert run(lamp, 29.05, 2., moving=False)[-1] is None


def test_green_replaces_red_only_when_it_lasts():
  lamp = LampMemory()
  lamp.update(0., planner=1)
  shown = [lamp.update(i * .05, planner=2 if i % 8 else 1) for i in range(1, 100)]
  assert set(shown) == {'red'}
  shown = run(lamp, 5., 5., planner=2)
  assert shown[5] == 'red' and shown[15] == 'green' and shown[-1] is None  # a free road, no light any more
  assert run(lamp, 10., 5., planner=2)[-1] is None
  assert run(lamp, 15., 9., seen='green')[-1] == 'green'
  assert lamp.update(24.05, seen='red') == 'red'  # at once
  assert lamp.update(24.1, seen='green', planner=1) == 'red'


def test_housing_without_color_and_a_new_drive():
  lamp = LampMemory()
  assert lamp.update(0., seen='unknown') == 'unknown'
  assert lamp.update(1.) == 'unknown'
  assert lamp.update(1.5, seen='unknown', planner=2) == 'green'
  assert lamp.update(9.) is None


def test_head_moves_on_with_the_road_keeps_its_color_and_is_passed():
  hold = SignalHold()
  hold.update(0., (RED,), speed=10.)
  for i in range(1, 11):
    rows = ((40. - i, 1., 5., True, 'unknown', .5),) if i % 5 == 0 else ()
    heads, hint, color = hold.update(i * .1, rows, speed=10.)
    assert len(heads) == 1 and heads[0][4] == color == 'red' and heads[0][0] == pytest.approx(40. - i) and hint is None
  near = SignalHold()
  near.update(0., ((8., 1., 5., True, 'red', .15),), speed=10.)
  for i in range(1, 6):
    heads, hint, color = near.update(i * .1, (), speed=10.)
  assert not heads and hint is None and color is None


def test_one_light_is_never_shown_twice():
  hold = SignalHold()
  hold.update(0., (SignalDirection('bearing', .02, .1, True, 'red', .15),), speed=5.)
  heads, _, _ = hold.update(.1, (RED,), speed=5.)
  assert heads == (RED,)
  heads, _, _ = hold.update(.2, ((70., 20., 5., False, 'unknown', .5),), speed=5.)  # no match: replaces it
  assert len(heads) == 1
  two = SignalHold()
  two.update(0., (RED, (40., 8., 5., True, 'green', .85)))
  heads, _, color = two.update(.1, (RED,))
  assert len(heads) == 2 and color == 'red'


def test_hint_keeps_the_shape_of_the_housing():
  hold = SignalHold()
  assert hold.update(0., (), (True, 'unknown', .5), planner=1) == ((), (True, 'red', 1 / 6), 'red')
  assert hold.update(1., ()) == ((), (True, 'red', 1 / 6), 'red')
  assert hold.update(1.1, (), planner=2)[1][1] == 'red'
  assert hold.update(30., ()) == ((), None, None)
