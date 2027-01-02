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
  assert api.state(params) == {'ok': True, 'styles': True, 'style': None, 'auto': False, 'route': False, 'autoReason': None,
                               'turns': False, 'turnsReason': None, 'hold': False,
                               'junction': False, 'tunnel': False, 'bikes': False, 'queue': False, 'signals': False, 'bus': False, 'queueReason': 'route'}
  assert api.choose(params, {'style': 3}) is None and api.state(params)['style'] == 3 and params['LongitudinalPersonality'] == 3
  assert api.choose(params, {'style': None}) is None and api.state(params)['style'] is None


@pytest.mark.parametrize('name,key', [('auto', 'AutoLaneChange'), ('route', 'NavLaneChange')])
def test_lane_changes_by_itself_bring_their_rules(params, name, key):
  assert api.choose(params, {name: True}) is None and api.state(params)[name]
  assert params[key] and params['LaneLineCheck'] == 3 and params['LaneChangeRearGuard']
  assert api.choose(params, {name: False}) is None and not params[key] and params['LaneLineCheck'] == 3


def test_junctions_need_the_lamp_only(params, monkeypatch):
  other = make('TOYOTA_RAV4_TSS2')
  assert api.choose(other, {'turns': True}) is None and other['Ev6NavSignal'] and api.state(other)['turns'] and 'LaneLineCheck' not in other
  monkeypatch.setattr(api, 'unavailable_reason', lambda _: 'spas_not_active')
  assert api.choose(params, {'turns': True}) == 'lamp' and 'Ev6NavSignal' not in params and api.state(other)['turns'] is False
  assert api.choose(other, {'turns': False}) is None and not other['Ev6NavSignal']


@pytest.mark.parametrize('more,reason', [({'name': 'TOYOTA_RAV4_TSS2'}, 'car'), ({'bsm': False}, 'car')])
def test_not_for_cars_that_do_not_see_behind(params, more, reason):
  other = make(**more)
  assert api.choose(other, {'route': True}) == reason and 'NavLaneChange' not in other
  assert api.choose(other, {'auto': True}) == reason and 'AutoLaneChange' not in other and 'LaneLineCheck' not in other
  assert api.choose(other, {'hold': True}) is None and other['SignalUntilChanged']


def test_needs_the_lamp_and_a_known_car(params, monkeypatch):
  assert api.vehicle(Params()) == (False, 'unknown') and not api.vehicle(make(planner=SUNNY_BLENDED))[0]
  for reason, expected in (('offroad', None), ('spas_not_active', 'lamp')):
    monkeypatch.setattr(api, 'unavailable_reason', lambda _, reason=reason: reason)
    assert api.vehicle(params)[1] == expected


@pytest.mark.parametrize('body', [None, [], {}, {'style': 4}, {'style': True}, {'style': '3'}, {'auto': 1}, {'route': 'on'}, {'turns': None}, {'hold': None}, {'other': True}, {'auto': False, 'hold': True}])
def test_nothing_else_is_taken(params, body):
  before = dict(params)
  assert api.choose(params, body) == 'unknown' and dict(params) == before


def test_the_rules_of_the_road_have_their_own_switches(params):
  for name, key in api.MANNERS.items():
    if name == 'queue':
      assert api.choose(params, {name: True}) == 'route' and key not in params
      assert api.choose(params, {'route': True}) is None
    assert api.choose(params, {name: True}) is None and params[key] and api.state(params)[name]
    assert api.choose(params, {name: False}) is None and not params[key]
  other = make(planner=SUNNY_BLENDED)
  assert api.choose(other, {'junction': True}) == 'planner' and 'JunctionClear' not in other and not api.state(other)['junction']
  assert api.choose(make('TOYOTA_RAV4_TSS2'), {'bikes': True}) is None and api.choose(make('TOYOTA_RAV4_TSS2'), {'queue': True}) == 'car'
