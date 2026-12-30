from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.ui.map_signal import BESIDE, HEIGHT, MapSignal, told


def signal(distance, highway=False):
  return MapSignal(NS(read=lambda now, speed: (distance(now) if callable(distance) else distance, highway)))


def head(z, color='red', x=1.):
  return z, x, 5., True, color, .2


def test_grey_until_the_camera_knows_the_color_and_then_the_same_one():
  view = signal(60.)
  (row,), hint, lamp, distance = view.update(1., 0., (), None, None, path=lambda d: .5)
  assert row == (60., .5 + BESIDE, HEIGHT, True, 'unknown', .5) and hint is None and lamp is None and distance == 60.
  (lit,), _, _, _ = view.update(1.1, 0., (head(48.),), None, 'red', path=lambda d: .5)
  assert lit[:4] == row[:4] and lit[4] == 'red'
  (lit,), hint, _, _ = view.update(1.2, 0., (), (True, 'green', .8), 'green')  # seen, but not where
  assert lit[4] == 'green' and hint is None
  rows, _, _, _ = view.update(1.3, 0., (head(8.),), None, 'red')  # another one, much nearer
  assert [r[0] for r in rows] == [8., 60.] and [r[4] for r in rows] == ['red', 'unknown']


def test_what_the_map_does_not_know_stays_as_the_camera_sees_it():
  rows = (head(40.),)
  assert signal(None).update(1., 10., rows, None, 'red') == (rows, None, 'red', None)
  far = signal(150.).update(1., 10., rows, None, 'red')
  assert far == (rows, None, 'red', 150.)
  assert signal(240.).update(1., 10., (), None, None)[3] is None


def test_a_motorway_without_lights_shows_no_tail_lamps_but_never_hides_a_stop():
  rows = (head(40.),)
  assert signal(None, True).update(1., 25., rows, None, 'red') == ((), None, None, None)
  assert signal(None, True).update(1., 25., rows, None, 'red', planner=1) == (rows, None, 'red', None)


def test_the_distance_runs_evenly():
  view = signal(lambda now: 150. - 10 * now + (6. if int(now) % 2 else 0.))
  seen = [view.update(i / 20, 10., (), None, None)[3] for i in range(1, 200)]
  steps = [a - b for a, b in zip(seen, seen[1:], strict=False)]
  assert min(steps) > 0 and max(steps) < 1.
  assert view.update(20., 0., (), None, None)[3] is None  # passed


@pytest.mark.parametrize('metres,metric,text', [(123., True, '120 m'), (13., True, '15 m'), (3., True, '5 m'), (100., False, '350 ft'), (None, True, '')])
def test_told(metres, metric, text):
  assert told(metres, metric) == text
