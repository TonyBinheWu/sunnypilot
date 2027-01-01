from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad.scene_road_paint import RED, WHITE, YELLOW
from openpilot.selfdrive.ui.paint_hold import PaintHold

XS = np.linspace(0, 100, 33)


def road(changing='off', bend=0.):
  line = lambda y: NS(x=XS, y=y + bend * XS ** 2)  # noqa: E731
  return NS(laneLines=[line(y) for y in (-5.1, -1.7, 1.7, 5.1)], laneLineProbs=[.9] * 4, roadEdges=[line(-7.), line(4.)], roadEdgeStds=[.2, .2],
            meta=NS(laneChangeState=changing))


def stroke(index, color, a, b, y):
  return index, color, tuple((float(z), y) for z in np.arange(a, b + .1, .5))


class Drive:
  def __init__(self, speed=10.):
    self.hold, self.now, self.speed, self.packet = PaintHold(), 100., speed, (0, ())
    self.step()

  def picture(self, *strokes, age=.2):
    self.packet = int((self.now - age) * 1e9), strokes

  def step(self, seconds=.2, model=None):
    self.now += seconds
    return self.hold.update(self.now, self.packet, self.now, road() if model is None else model, self.speed)


def test_a_red_line_at_the_road_side_moves_back_with_us_and_stays_between_two_pictures():
  d = Drive()
  d.picture(stroke(5, RED, 4, 30, 3.8))
  row, = d.step(.2)
  assert row == [5, 2, 0., 26., -.2]
  for _ in range(5):
    row, = d.step()
  assert row[2:4] == [-10., 16.]  # 10 m further
  d.picture(stroke(5, RED, 4, 30, 3.8))
  row, = d.step(.2)
  assert row[2:4] == [-12., 26.]  # one piece, as far back as is shown


def test_a_new_picture_takes_away_what_is_not_there_any_more():
  d = Drive(speed=0.)
  d.picture(stroke(4, YELLOW, 4, 30, -6.8), stroke(3, WHITE, 10, 15, 5.1))
  assert len(d.step()) == 2
  d.picture(stroke(4, YELLOW, 20, 30, -6.8))
  row, = d.step()
  assert row == [4, 1, 20., 30., .2]


def test_dashes_stay_dashes():
  d = Drive(speed=0.)
  d.picture(stroke(0, WHITE, 5, 9, -5.1), stroke(0, WHITE, 14, 18, -5.1))
  assert [row[2:4] for row in d.step()] == [[5., 9.], [14., 18.]]


@pytest.mark.parametrize('case', ['late', 'aside', 'guide', 'changing', 'gone'])
def test_what_is_not_shown(case):
  d, model = Drive(speed=0.), road()
  d.picture(stroke(5, RED, 4, 30, 1.5 if case == 'aside' else 3.8), age=2. if case == 'late' else .2)
  if case == 'guide':
    model.roadEdgeStds = [.2, .9]
  if case == 'changing':
    assert d.step() and not d.step(model=road('laneChangeStarting')) and not d.step()
  elif case == 'gone':
    assert d.step()
    assert not [d.step() for _ in range(18)][-1]
  else:
    assert not d.step(model=model)
