import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.navigation import courtesy
from openpilot.selfdrive.navigation.road_ahead import Pieces
from openpilot.selfdrive.navigation.tests.test_road_ahead import LAT, LON, road, way

OURS = way([(0, -50), (0, 60), (0, 300)])


def test_junctions_are_where_other_roads_meet_ours():
  found = road(OURS, way([(-60, 60), (0, 60), (60, 60)], 'residential'), way([(0, 90), (60, 90)], 'residential'))
  found.update(LAT, LON, 0., 0., meets=True)
  (a, b), (c, d) = found.meets
  assert a < 60 < b and b - a < 9 and (a + b) / 2 == pytest.approx(60, abs=.5) and c < 90 < d


@pytest.mark.parametrize('other', [
  way([(-60, 40), (60, 42)], 'primary'),                # passes above or below, no common corner
  way([(0, 60), (3, 120)], 'primary'),                  # a road that only parts slowly
  way([(0, 60), (40, 60)], 'service'),                  # a yard
  way([(-60, 220), (0, 220), (60, 220)], 'residential'),  # far away
])
def test_no_junction(other):
  found = road(OURS, other)
  found.update(LAT, LON, 0., 0., meets=True)
  assert found.meets == []


def test_junctions_need_pieces():
  assert courtesy.junctions(Pieces([], LAT, LON), np.array([[0., 0.], [9., 0.]])) == []


@pytest.mark.parametrize('junction,speed,lead,conflict', [
  ((10., 18.), 5., (20., 0.), True),    # we would stand on it
  ((10., 18.), 5., (14., 0.), False),   # the lead stands before it, so do we
  ((10., 18.), 5., (40., 0.), False),   # there is room behind it
  ((10., 18.), 5., (20., 6.), False),   # the lead goes on
  ((-2., 6.), 0., (9., 0.), False),     # too late, we are on it
])
def test_keep_clear(junction, speed, lead, conflict):
  assert (courtesy.keep_clear(junction, speed, lead) is not None) == conflict


def test_too_late_to_stop_is_said():
  assert courtesy.keep_clear((10., 18.), 5., (20., 0.))['possible'] and not courtesy.keep_clear((10., 18.), 9., (20., 0.))['possible']


def drive(tmp_path, steps, lead=None, junction=(), speed=lambda t: 0., targets=lambda t: (), objects=lambda t: (), **state):
  sent = []
  recorder = courtesy.Recorder(sent.append, tmp_path / 'cases.jsonl')
  for i in range(steps):
    t = i * .1
    if i % 10 == 0:
      recorder.junctions_from([(a - recorder.driven + courtesy.FRONT, b - recorder.driven + courtesy.FRONT) for a, b in junction], recorder.driven)
    car = NS(vEgo=speed(t), gearShifter='drive', steeringAngleDeg=0.)
    recorder.update(100. + t, car, {'engaged': True, 'gas': False, 'brake': False, **state}, lead(t, recorder.driven) if lead else None,
                    objects(t), targets(t), None)
  return sent


def test_a_car_that_stops_on_the_junction_is_recorded_once(tmp_path):
  # A queue stands 30 m ahead, the junction lies before it, we stop behind the queue and leave after 10 s
  def speed(t):
    return 5. if t < 4.8 else 0. if t < 15 else 6.
  sent = drive(tmp_path, 260, lambda t, driven: (30. - driven, 0.) if t < 15 else (60., 9.), [(16., 24.)], speed)
  assert [row['case'] for row in sent] == ['keep_clear']
  assert sent[0]['possible'] and sent[0]['stood_on_junction'] == pytest.approx(10.2, abs=1.) and sent[0]['engaged']
  assert [{k: v for k, v in row.items() if k != 'time'} for row in courtesy.read(tmp_path / 'cases.jsonl')] == sent


@pytest.mark.parametrize('source', ['radar', 'camera'])
def test_somebody_crosses_while_we_stand(tmp_path, source):
  def place(t):
    return 12., 14. - 5 * t
  crossing = {'targets': lambda t: [(('frontRadar', 3), *place(t), 0.), (('frontRadar', 4), 20., 5., 0.)] if t < 5 else ()} if source == 'radar' else \
             {'objects': lambda t: [('car', *place(t), None)] if t < 5 else ()}
  sent = drive(tmp_path, 100, **crossing)
  assert [row['case'] for row in sent] == ['let_pass'] and sent[0]['to'] == 'left' and not sent[0]['moved']
  assert sent[0]['source'] == ('frontRadar' if source == 'radar' else 'camera')


def test_waiting_and_passing_cars_are_nothing(tmp_path):
  def targets(t):
    return [(('frontRadar', 1), 8., 0., 0.), (('frontRadar', 2), 60. - 9 * t, -4., -9.), (('frontRadar', 5), 9., 3.4, 0.)]
  assert drive(tmp_path, 80, targets=targets) == []


def test_old_junctions_are_forgotten():
  recorder = courtesy.Recorder(lambda row: None, '/nowhere/x')
  recorder.last = 1.
  recorder.junctions_from([(10., 18.)], 0.)
  recorder.update(1.2, NS(vEgo=1., gearShifter='drive', steeringAngleDeg=0.), {'engaged': False, 'gas': False, 'brake': False}, None, (), (), None)
  assert recorder.places
  recorder.last = 6.
  recorder.update(6.1, NS(vEgo=1., gearShifter='drive', steeringAngleDeg=0.), {'engaged': False, 'gas': False, 'brake': False}, None, (), (), None)
  assert not recorder.places


def test_list_stays_short(tmp_path, monkeypatch):
  monkeypatch.setattr(courtesy, 'KEEP', 5)
  recorder = courtesy.Recorder(lambda row: None, tmp_path / 'c.jsonl')
  for i in range(9):
    recorder.keep({'case': 'keep_clear', 'seconds': i})
  assert [row['seconds'] for row in courtesy.read(tmp_path / 'c.jsonl')] == [4, 5, 6, 7, 8] and math.isfinite(courtesy.read(tmp_path / 'c.jsonl')[0]['time'])
