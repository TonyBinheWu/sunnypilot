from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.ui import surroundings as module
from openpilot.selfdrive.ui.lane_place import LanePlace, lane_candidates

FINE = dict(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)


def road(probs=(.9, .9, .9, .9), lines=(-5.2, -1.7, 1.7, 5.2), edges=(-9., 9.), stds=(.2, .2), **meta):
  xs = [0., 20., 60.]
  return NS(laneLines=[NS(x=xs, y=[y] * 3) for y in lines], laneLineProbs=list(probs), roadEdges=[NS(x=xs, y=[y] * 3) for y in edges], roadEdgeStds=list(stds),
            meta=NS(**{'laneChangeState': 'off', 'laneChangeDirection': 'none', 'leftLaneMark': 10, 'rightLaneMark': 10, **meta}))


@pytest.mark.parametrize('total,change,marks,lanes', [
  (3, {}, (10, 10), (2,)),                                              # a lane on each side
  (4, {}, (10, 10), (2, 3)),                                            # two answers
  (2, dict(probs=(.9, .9, .9, .05), edges=(-9., 2.2)), (10, 11), (2,)),  # the edge right beside us
  (4, dict(probs=(.9, .9, .9, .05), edges=(-9., 4.6)), (10, 11), (4,)),  # a hard shoulder behind a solid line
  (3, dict(probs=(.05, .9, .9, .9)), (21, 10), (1,)), (3, dict(probs=(.9, .9, .9, .9)), (24, 10), (1,)),  # yellow: the other direction
  (2, {}, (10, 10), ()),                                                # the map has fewer lanes than the camera sees
  (3, dict(probs=(.9, .3, .9, .9)), (10, 10), ()), (None, {}, (10, 10), ()), (1, {}, (10, 10), ()), (3, dict(lines=(-9, -4, 4, 9)), (10, 10), ()),
])
def test_candidates(total, change, marks, lanes):
  assert lane_candidates(total, road(**change), marks) == lanes


def test_lane_is_shown_once_it_lasts_and_goes_with_a_contradiction():
  place = LanePlace()
  assert [place.update(t / 10, 3, road()) for t in range(17)][13:] == [None, None, (2, 3), (2, 3)]
  assert place.update(2., 3, road(probs=(.9, .9, .9, .4))) == (2, 3)
  assert place.update(2.1, 3, road(), changing=True) is None
  for t in range(30, 50):
    place.update(t / 10, 3, road())
  assert place.value == (2, 3) and place.update(5., 4, road()) is None


@pytest.fixture
def world(monkeypatch):
  sm = {'carState': NS(canValid=True, canTimeout=False, vEgo=20., steeringAngleDeg=0., gearShifter='drive'), 'modelV2': road(),
        'liveTracks': NS(points=[], standing=[], behind=[], errors=NS(**FINE))}
  old = set()
  monkeypatch.setattr(module, 'fresh', lambda sm, name, age, now: name not in old)
  return sm, old


def point(d, right, **more):
  return NS(**{'dRel': d, 'yRel': -right, 'vRel': 0., 'measured': True, 'radarSource': 'corner430', 'motion': 'stands', **more})


def test_what_stands(world):
  sm, _ = world
  sm['liveTracks'].standing = [point(-5., 3.), point(4., -4.)]
  sm['liveTracks'].points = [point(4.5, -4.2, radarSource='corner180'), point(20., 4., radarSource='corner180'), point(20., 0., radarSource='corner180'),
                             point(25., 4., radarSource='corner180', motion='ahead'), point(30., 4., radarSource='frontRadar')]
  assert module.Surroundings().update(sm, 1.)['still'] == [(4., -4.), (-5., 3.), (20., 4.)]


def test_why_a_lane_change_waits(world):
  sm, _ = world
  sm['modelV2'] = road(laneChangeState='preLaneChange', laneChangeDirection='right', laneChangeHold='coming', laneChangeHoldSeconds=2.64)
  sm['liveTracks'].behind = [point(-30., 3.4, vRel=8., motion='ahead')]
  assert module.Surroundings().update(sm, 1.)['hold'] == {'side': 'right', 'why': 'coming', 'seconds': 2.6, 'at': [-30., 8.]}
  sm['modelV2'].meta.laneChangeHold = 'solid'
  assert module.Surroundings().update(sm, 1.)['hold'] == {'side': 'right', 'why': 'solid', 'seconds': 2.6, 'at': None}


@pytest.mark.parametrize('missing', ['carState', 'modelV2'])
def test_old_data_says_nothing(world, missing):
  sm, old = world
  old.add(missing)
  assert module.Surroundings().update(sm, 1., 3) == {'marks': [0, 0], 'still': [], 'hold': None, 'lane': None}


def test_lanes_without_our_own(world):
  sm, _ = world
  value = module.Surroundings().update(sm, 1., 4)
  assert value['lane'] == [0, 4] and value['marks'] == [10, 10]


def test_two_wheelers_that_our_detector_misses():
  from openpilot.selfdrive.ui.onroad.scene_radar_classes import Point, RadarClasses
  classes, t = RadarClasses(), 10.

  def step(rows=(), **points):
    nonlocal t
    t += .05
    return classes.update(list(rows), None, {key.replace('_', ':'): Point(d, y, v, t, told) for key, (d, y, v, told) in points.items()}, t, 10.)
  camera, radar = (15., -3., 1., 3), (15.8, -3.2, 1., 0)
  assert not any(step(corner180_4=camera, frontRadar_40=radar)[1] for _ in range(10))  # not at once
  step(corner180_4=camera, frontRadar_40=radar)
  _, linked = step(corner180_4=camera, frontRadar_40=radar)
  assert [(row[0], row[4]) for row in linked] == [('motorcycle', 'frontRadar:40')]
  assert [row[4] for row in step(corner180_4=camera)[1]] == ['corner180:4']
  rows, linked = step([('motorcycle', 16.4, -3., None)], corner180_4=camera)  # our detector has it already
  assert len(rows) == 1 and not linked
  assert not step(corner180_4=(15., -3., 1., 2))[1]


def test_heading_that_the_corner_radar_tells():
  from openpilot.selfdrive.ui.vehicle_headings import Headings, told_headings
  data = NS(hasDisplayData=True, displayPoints=[point(-20., 3.4, trackId=2100, motion='oncoming', heading=3.1), point(-9., 3.4, trackId=2101, heading=.4)])
  told = told_headings(data)
  assert told == {('corner430', 2100): 3.1}
  headings = Headings()
  headings.update([(('corner430', 2100), -20., 3.4, -12.)], 15., 0., 1., None, told)
  assert abs(abs(headings.rows[0][2]) - 3.1) < .1


def test_a_stopped_car_that_was_seen_driving_is_a_vehicle():
  from openpilot.selfdrive.ui.driving_intent import CornerVehicles
  data = NS(hasDisplayData=False, cornerScanMonoTime=0, errors=NS(**FINE),
            points=[point(20., 3.4, radarSource='corner180', trackId=1, motion='stopped', vLead=0.),
                    point(25., -3.4, radarSource='corner180', trackId=2, vLead=0.)])
  assert CornerVehicles().positions(data, NS(vEgo=0., steeringAngleDeg=0.), 1.) == ((20., 3.4),)
