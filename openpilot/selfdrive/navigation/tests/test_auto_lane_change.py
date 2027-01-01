from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navigation.auto_lane_change import AutoLaneChange, dashed
from openpilot.selfdrive.ui.tests.test_lane_suggestion import Road, lead

ON = {'AutoLaneChange': 1, 'LaneLineCheck': 3, 'LaneChangeRearGuard': 1}


def run(seconds, values=ON, road=None, rear=True, **more):
  road = road or Road(**more)
  for key, value in {'steeringPressed': False, 'brakePressed': False, 'gasPressed': False}.items():
    if not hasattr(road['carState'], key):
      setattr(road['carState'], key, value)
  road.setdefault('selfdriveState', NS(alertSize='none'))
  road.setdefault('driverMonitoringState', NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                              visionPolicyState=NS(faceDetected=True, isDistracted=False)))
  road.valid = road.seen = dict.fromkeys((*road, 'liveTracks'), True)
  sent = []
  changer = AutoLaneChange(NS(get_bool=lambda k: bool(values.get(k)), get_int=lambda k: int(values.get(k, 0)), get=lambda k: None), sent.append, lambda: road.now)
  changer.rear = rear
  monitor = NS(reset=lambda: None, update=lambda sm, now, **kw: (changer.update(sm, now), None)[1])
  road.drive(seconds, monitor)
  return sent


def test_it_asks_once_behind_a_slow_vehicle_with_room_beside():
  sent = run(30)
  assert len(sent) == 1 and sent[0]['side'] == 'left' and sent[0]['auto'] is True
  assert sent[0]['stamp'] > 103.9  # three seconds behind it, one more until the place is sure


@pytest.mark.parametrize('missing', list(ON))
def test_never_without_its_switch_and_the_rules(missing):
  assert not run(10, {**ON, missing: 0})


@pytest.mark.parametrize('more', [
  {'carState__leftLaneLine': -1, 'carState__rightLaneLine': -1}, {'carState__leftLaneLine': 11, 'carState__rightLaneLine': 11},
  {'carState__leftLaneLine': 20, 'carState__rightLaneLine': 21}, {'carState__brakePressed': True}, {'carState__gasPressed': True},
  {'carState__steeringPressed': True}, {'carControl__longActive': False}, {'radarState__leadOne': lead(40., 31.)},
])
def test_not_over_other_lines_or_against_the_driver(more):
  assert not run(10, **more)


def test_not_in_town_speed_and_not_without_a_rear_radar():
  assert not run(10, carState__vEgo=15., radarState__leadOne=lead(25., 14.))
  assert not run(10, rear=False)


@pytest.mark.parametrize('name,value', [('faceDetected', False), ('isDistracted', True), ('cameraUnavailable', True), ('dm2Disabled', True),
                                        ('lockout', True), ('alertLevel', 'one')])
def test_only_while_the_driver_looks_ahead(name, value):
  road = Road()
  road['driverMonitoringState'] = NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                     visionPolicyState=NS(faceDetected=True, isDistracted=False))
  state = road['driverMonitoringState']
  setattr(state if hasattr(state, name) else state.visionPolicyState, name, value)
  assert not run(10, road=road)


def test_the_style_decides_how_readily():
  first = {level: (run(20, {**ON, 'DrivingStyles': 1, 'LongitudinalPersonality': level}) or [{'stamp': 0}])[0]['stamp'] for level in (0, 1, 2, 3)}
  assert 0 == first[3] and first[0] < first[1] < first[2]


def test_dashed():
  assert dashed(10) and dashed(15) and not any(dashed(v) for v in (-1, 0, 11, 14, 20, 25, 30))
