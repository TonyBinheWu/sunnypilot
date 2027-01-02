from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navigation.auto_lane_change import AutoLaneChange
from openpilot.selfdrive.navigation.lane_belief import Road as Way
from openpilot.selfdrive.navigation.merging import Merging
from openpilot.selfdrive.ui.tests.test_lane_suggestion import Road, lead

MAIN = {'link': False, 'lanes': 4, 'joins': None}


def way(now, kind='motorway', link=True, lanes=None, joins=100.):
  return Way(now, kind, link, lanes, joins=joins)


class Drive:
  def __init__(self):
    self.merging, self.now = Merging(), 100.

  def go(self, seconds, lines, changing=False, speed=20., **road):
    for _ in range(round(seconds * 10)):
      self.now = round(self.now + .1, 3)
      side = self.merging.update(self.now, way(self.now, **road), NS(vEgo=speed, leftLaneLine=lines[0], rightLaneLine=lines[1]), changing)
    return side


def test_from_the_dashed_line_until_we_are_over():
  car = Drive()
  assert car.go(10, (11, 11)) is None and car.go(.4, (10, 11)) is None
  assert car.go(.3, (10, 11)) == 'left' and car.go(4, (10, 11), **MAIN) == 'left'
  assert car.go(4, (10, 10), changing=True, **MAIN) == 'left'
  assert car.go(.2, (10, 10), **MAIN) is None and car.go(9, (10, 11), **MAIN) is None  # not for the next lane as well


def test_the_other_lane_of_the_ramp_is_not_the_main_road():
  car = Drive()
  car.go(10, (11, 11))
  assert car.go(3, (21, 10)) is None and car.go(3, (-1, 10)) is None and car.go(3, (10, 0)) is None


@pytest.mark.parametrize('before,after', [
  ({'joins': 400.}, {'joins': 300.}), ({'joins': None}, {'joins': None}), ({'kind': 'secondary'}, {'kind': 'secondary'}),
  (MAIN, {}), ({}, {'speed': 8.}),
])
def test_not_elsewhere(before, after):
  car = Drive()
  car.go(10, (11, 11), **before)
  assert car.go(3, (10, 11), **after) is None


def test_passing_an_exit_is_no_ramp():
  car = Drive()
  car.go(10, (10, 11), **MAIN)
  assert car.go(6, (10, 11)) is None and car.go(10, (10, 11), **MAIN) is None


def test_it_ends_when_the_lane_goes_on():
  car = Drive()
  car.go(10, (11, 11))
  assert car.go(5, (10, 11)) == 'left' and car.go(11, (10, 11), **MAIN) is None
  car = Drive()
  car.go(10, (11, 11))
  assert car.go(1, (10, 11)) == 'left' and car.go(2, (10, 10), **MAIN) is None


def merge(values, seconds=8, lit=True, **more):
  """(presses, seconds that it is only signalled) from the dashed line on."""
  road = Road(radarState__leadOne=lead(), **more)
  car = road['carState']
  for key in ('steeringPressed', 'brakePressed', 'gasPressed'):
    setattr(car, key, False)
  car.leftLaneLine = car.rightLaneLine = 11
  road['selfdriveState'] = NS(alertSize='none')
  road['driverMonitoringState'] = NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                     visionPolicyState=NS(faceDetected=True, isDistracted=False))
  road.valid = road.seen = road.alive = road.recv_time = dict.fromkeys((*road, 'liveTracks'), True)
  sent, signals, start = [], [], road.now
  params = NS(get_bool=lambda k: bool(values.get(k)), get_int=lambda k: int(values.get(k, 0)), get=lambda k: None)
  changer = AutoLaneChange(params, sent.append, lambda: road.now, signals.append)
  changer.rear = True

  def step(sm, now, **_):
    if now - start > 10:
      car.leftLaneLine = 10
    if sent and lit:
      car.leftBlinker = now - sent[0]['stamp'] > 3
    changer.update(sm, now, way(now))
  road.drive(10 + seconds, NS(reset=lambda: None, update=step))
  return sent, len(signals) * .2, changer


RULES = {'LaneLineCheck': 3, 'LaneChangeRearGuard': 1}
TURNS = {'CanfdBlinkerKick': 1, 'Ev6NavSignal': 1}


def test_with_its_switch_it_changes_lanes():
  sent, signalled, changer = merge({**RULES, 'NavLaneChange': 1})
  assert [row['side'] for row in sent] == ['left'] and changer.why == 'merge' and not signalled


def test_otherwise_it_signals():
  sent, signalled, _ = merge(TURNS)
  assert not sent and signalled > 4
  assert merge({**TURNS, 'Ev6NavSignal': 0})[:2] == ([], 0)


@pytest.mark.parametrize('more', [{'carControl__longActive': False}, {'carState__leftBlindspot': True}])
def test_when_it_cannot_change_lanes_it_signals(more):
  sent, signalled, _ = merge({**RULES, **TURNS, 'NavLaneChange': 1}, **more)
  assert not sent and 2 < signalled < 6


def test_a_press_that_lights_nothing():
  sent, signalled, _ = merge({**RULES, 'NavLaneChange': 1}, lit=False)
  assert len(sent) == 1 and 1 < signalled < 4
