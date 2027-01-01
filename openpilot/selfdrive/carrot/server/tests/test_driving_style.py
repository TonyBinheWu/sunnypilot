import pytest

from openpilot.cereal import car
from openpilot.common.driving_planner import FORMOSA_10, SUNNY_BLENDED
from openpilot.selfdrive.carrot.server.features import driving_style as api


class Params(dict):
  def get_bool(self, key):
    return bool(self.get(key, False))

  def get_int(self, key):
    return int(self.get(key, 0))

  put_int = put_bool = dict.__setitem__


@pytest.fixture
def params(monkeypatch):
  monkeypatch.setattr(api, 'unavailable_reason', lambda _: None)
  return make()


def make(name='KIA_EV6', planner=FORMOSA_10, bsm=True):
  cp = car.CarParams.new_message()
  cp.carFingerprint, cp.enableBsm, cp.openpilotLongitudinalControl, cp.drivingPlannerMode = name, bsm, True, planner
  return Params(CarParams=cp.to_bytes(), LongitudinalPersonality=1)


def test_a_style_is_a_gap_level_and_can_be_left_again(params):
  assert api.state(params) == {'ok': True, 'styles': True, 'style': None, 'auto': False, 'autoReason': None, 'hold': False}
  assert api.choose(params, {'style': 3}) is None and api.state(params)['style'] == 3 and params['LongitudinalPersonality'] == 3
  assert api.choose(params, {'style': None}) is None and api.state(params)['style'] is None


def test_lane_changes_by_itself_bring_their_rules(params):
  assert api.choose(params, {'auto': True}) is None
  assert params['AutoLaneChange'] and params['LaneLineCheck'] == 3 and params['LaneChangeRearGuard']
  assert api.choose(params, {'auto': False}) is None and not params['AutoLaneChange'] and params['LaneLineCheck'] == 3


@pytest.mark.parametrize('more,reason', [({'name': 'TOYOTA_RAV4_TSS2'}, 'car'), ({'bsm': False}, 'car')])
def test_not_for_cars_that_do_not_see_behind(params, more, reason):
  other = make(**more)
  assert api.choose(other, {'auto': True}) == reason and 'AutoLaneChange' not in other and 'LaneLineCheck' not in other
  assert api.choose(other, {'hold': True}) is None and other['SignalUntilChanged']


def test_needs_the_lamp_and_a_known_car(params, monkeypatch):
  assert api.vehicle(Params()) == (False, 'unknown') and not api.vehicle(make(planner=SUNNY_BLENDED))[0]
  for reason, expected in (('offroad', None), ('spas_not_active', 'lamp')):
    monkeypatch.setattr(api, 'unavailable_reason', lambda _, reason=reason: reason)
    assert api.vehicle(params)[1] == expected


@pytest.mark.parametrize('body', [None, [], {}, {'style': 4}, {'style': True}, {'style': '3'}, {'auto': 1}, {'hold': None}, {'other': True}, {'auto': False, 'hold': True}])
def test_nothing_else_is_taken(params, body):
  before = dict(params)
  assert api.choose(params, body) == 'unknown' and dict(params) == before
