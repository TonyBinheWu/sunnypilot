import pytest

from opendbc.car.hyundai.values import HyundaiFlags
from openpilot.cereal import car
from openpilot.selfdrive.carrot.server.features import vehicle
from openpilot.selfdrive.carrot.server.features.intro.reconfigure import SetupError


class Params:
  def __init__(self, fail=None, **values):
    self.values = {'CanfdHDA2': 2, 'HyundaiCameraSCC': 0, 'IsOffroad': True} | values
    self.fail = fail

  def get(self, key): return self.values.get(key)
  def get_int(self, key): return int(self.values.get(key, 0))
  def get_bool(self, key): return bool(self.values.get(key))

  def put_int(self, key, value):
    if key == self.fail and value:
      raise OSError
    self.values[key] = value


def cp(**fields):
  return car.CarParams.new_message(**fields).to_bytes()


def test_summary_reports_the_recognized_harness():
  flags = int(HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2)
  state = vehicle.summary(Params(CarParamsPersistent=cp(brand='hyundai', flags=flags, openpilotLongitudinalControl=True)))
  assert state == {'brand': 'hyundai', 'canfd': True, 'hda2': True, 'longitudinal': 'openpilot', 'harness': 'ok',
                   'offroad': True, 'settings': {'CanfdHDA2': 2, 'HyundaiCameraSCC': 0}}
  assert vehicle.describe(cp(brand='hyundai', flags=flags, dashcamOnly=True))['harness'] == 'mismatch'
  assert vehicle.describe(cp(brand='toyota'))['harness'] == 'not_applicable'


@pytest.mark.parametrize('raw', [None, b'', b'damaged', cp(brand='mock')])
def test_unknown_vehicle_is_not_guessed(raw):
  assert vehicle.describe(raw) == {'brand': '', 'canfd': None, 'hda2': None, 'longitudinal': None, 'harness': 'unknown'}


def test_harness_change_is_guarded_verified_and_recorded():
  params, guards, history = Params(), [], []
  assert vehicle.change(params, {'CanfdHDA2': 1, 'HyundaiCameraSCC': 1}, lambda: guards.append(1), lambda *row: history.append(row))
  assert params.values['CanfdHDA2'] == params.values['HyundaiCameraSCC'] == 1
  assert len(guards) == 3 and history == [('CanfdHDA2', 2, 1), ('HyundaiCameraSCC', 0, 1)]
  assert not vehicle.change(params, {'CanfdHDA2': 1}, lambda: None, lambda *row: history.append(row))
  assert len(history) == 2


@pytest.mark.parametrize('body', [None, {}, {'CanfdHDA2': True}, {'CanfdHDA2': 3}, {'CanfdHDA2': '1'}, {'NNFF': 1}])
def test_only_known_harness_choices_are_accepted(body):
  with pytest.raises(SetupError, match='invalid_selection'):
    vehicle.change(Params(), body, lambda: None, lambda *row: None)


def test_refused_or_failed_change_leaves_the_previous_harness():
  def refuse():
    raise SetupError('park_required')
  params = Params()
  with pytest.raises(SetupError, match='park_required'):
    vehicle.change(params, {'CanfdHDA2': 1}, refuse, lambda *row: None)
  params.fail = 'HyundaiCameraSCC'
  with pytest.raises(SetupError, match='write_failed'):
    vehicle.change(params, {'CanfdHDA2': 1, 'HyundaiCameraSCC': 1}, lambda: None, lambda *row: None)
  assert (params.values['CanfdHDA2'], params.values['HyundaiCameraSCC']) == (2, 0)
