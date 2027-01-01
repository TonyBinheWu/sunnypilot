"""Turns at junctions: told to the model in time, and as tight as its own way."""
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib.desire_lib.constants import BLINKER_RIGHT
from openpilot.selfdrive.controls.lib.desire_lib.maneuver_classifier import classify_maneuver_type
from openpilot.selfdrive.controls.lib.hkg_phase1 import TurnPlan


def kind(kph=21, near=3., far=3.9, lane=False, edge=False, seen=0, expected=False, atc='', accel=-.8):
  side = NS(lane_available=lane, edge_available=edge, lane_exist_count=NS(counter=seen), dist_to_edge=near, dist_to_edge_far=far)
  return classify_maneuver_type(BLINKER_RIGHT, NS(vEgo=kph / 3.6, aEgo=accel), side, expected, atc, 'lane_change')


@pytest.mark.parametrize('kw,result', [
  ({}, 'turn'),                                       # 95.1 s of the recorded turn: the curb goes back
  ({'far': 3.2}, 'lane_change'),                      # a straight curb
  ({'far': 3.2, 'expected': True}, 'turn'),           # the model sees the turn
  ({'kph': 29}, 'lane_change'), ({'kph': 29, 'far': 4.5}, 'turn'),
  ({'lane': True, 'seen': 40}, 'lane_change'),        # there is a lane to change to
  ({'far': 3., 'atc': 'turn right'}, 'turn'),         # the route says so
  ({'far': 3., 'atc': 'fork right'}, 'lane_change'),
])
def test_a_turn_from_the_lane_beside_the_curb(kw, result):
  assert kind(**kw) == result


def model(action=-.054, way=-.07, desire='turnLeft', speed=3.6, **kw):
  return NS(action=NS(desiredCurvature=action), meta=NS(desire=desire, laneChangeState=kw.get('change', 'off')),
            velocity=NS(x=[speed] * 33), orientationRate=NS(z=[way * speed] * kw.get('n', 33)))


def car(kph=13, **kw):
  return NS(**{'vEgo': kph / 3.6, 'standstill': False, 'leftBlinker': True, 'rightBlinker': False} | kw)


def run(m, c, seconds=1., active=True, plan=None):
  plan = plan or TurnPlan()
  return [plan.update(m, c, .01, active=active) for _ in range(round(seconds * 100))]


def test_it_goes_to_the_way_of_the_model_and_no_further():
  extra = run(model(), car())
  assert extra[-1] == pytest.approx(-.016) and max(abs(b - a) for a, b in zip(extra, extra[1:], strict=False)) <= .00051
  assert run(model(way=-.2), car())[-1] == pytest.approx(-.025)           # not more than that
  assert run(model(action=-.03, way=-.05), car())[-1] == pytest.approx(-.015)
  right = run(model(.054, .07, 'turnRight'), car(leftBlinker=False, rightBlinker=True))
  assert right[-1] == pytest.approx(.016)


@pytest.mark.parametrize('m,c', [
  (model(way=-.05), car()),                 # its way gets wider: the turn ends
  (model(way=.07), car()), (model(desire='none'), car()), (model(change='laneChangeStarting'), car()), (model(n=5), car()),
  (model(way=float('nan')), car()), (model(action=-.01), car()),
  (model(), car(35)), (model(), car(3)), (model(), car(standstill=True)), (model(), car(rightBlinker=True))])
def test_where_it_adds_nothing(m, c):
  assert run(m, c)[-1] == 0


def test_it_waits_for_the_torque_and_for_three_pictures():
  plan = TurnPlan()
  assert run(model(), car(), .14, plan=plan)[-1] == 0
  before = run(model(), car(), .2, plan=plan)[-1]
  assert before < 0 and plan.update(model(), car(), .01, active=True, limited=True) == before
  assert abs(plan.update(model(way=-.05), car(), .01, active=True, limited=True)) < abs(before)  # less is always possible


def test_the_driver_takes_it_away_at_once_and_the_end_is_smooth():
  plan = TurnPlan()
  run(model(), car(), plan=plan)
  assert plan.update(model(way=-.05), car(), .01, active=True) == pytest.approx(-.0145)
  assert plan.update(model(), car(), .01, active=False) == 0
