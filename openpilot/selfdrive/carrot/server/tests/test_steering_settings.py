import json
from pathlib import Path

import pytest

from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.cereal import car
from openpilot.selfdrive.carrot.server.features import steering_settings as steering
from openpilot.selfdrive.carrot.server.features.intro.reconfigure import SetupError
from openpilot.selfdrive.carrot.server.tests.test_vehicle_summary import Params as Base

ADAS = HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2


class Params(Base):
  def put_bool(self, key, value):
    assert key in steering.BOOLS
    self.values[key] = bool(value)

  def put_int(self, key, value):
    assert key not in steering.BOOLS
    super().put_int(key, value)


def saved(platform=CAR.KIA_EV6, flags=ADAS, control='torque', brand='hyundai', **values):
  specs = platform.config.specs
  cp = car.CarParams.new_message(brand=brand, carFingerprint=str(platform), flags=int(flags), steerControlType=control,
                                 wheelbase=specs.wheelbase, steerRatio=specs.steerRatio)
  cp.lateralTuning.init('torque').latAccelFactor = 3.2
  return Params(CarParamsPersistent=cp.to_bytes(), **values)


def write(params, body, guard=lambda: None):
  return steering.change_steering(params, body, guard, lambda *row: None)


def test_ev6_gets_the_servo_with_its_learning_status():
  state = steering.summary(saved(Ev6AngleServo=1, Ev6ServoLearningStatus='ok', LowSpeedSteerReserve=True))
  assert state['supported'] and state['choices']['Ev6AngleServo'] == [0, 1, 2] and state['learning'] == 'ok'
  assert state['values']['Ev6AngleServo'] == 1 and state['ranges']['LatSmoothSec'] == [1, 30]
  assert state['blocked'] is None  # the ADAS ECU path keeps its own torque bands
  assert steering.summary(saved(flags=ADAS | HyundaiFlags.CAMERA_SCC, LowSpeedSteerReserve=True))['blocked'] == 'demand'
  assert steering.summary(saved(flags=ADAS | HyundaiFlags.CAMERA_SCC, LowSpeedSteerReserve=True, SteerSpeedBands=True))['blocked'] is None
  assert steering.summary(saved(LateralTorqueCustom=1))['blocked'] == 'custom'


def test_recommended_steering_fits_the_car():
  from openpilot.selfdrive.carrot.server.features.intro import recommended

  def targets(params):
    return recommended.steering(params.get('CarParamsPersistent'), params)
  assert targets(saved()) == {'SteerSpeedBands': True, 'KiaTurnInAssist': True, 'Ev6AngleServo': 1}
  assert targets(saved(Ev6AngleServo=2))['Ev6AngleServo'] == 2
  assert 'Ev6AngleServo' not in targets(saved(CAR.KIA_SORENTO_2024))  # its tables are an estimate
  assert targets(saved(brand='toyota')) == {} == recommended.steering(None, Params())
  for key, value in targets(saved()).items():
    assert value in recommended.OPTIONS[key] and (type(value) is bool) == (key in steering.BOOLS)


def test_other_torque_steered_hkg_is_held_to_85():
  params = saved(CAR.KIA_SORENTO_2024)
  assert steering.summary(params)['choices']['Ev6AngleServo'] == [0, 1]
  assert write(params, {'Ev6AngleServo': 1, 'SteerSpeedBands': 1})
  assert params.values['Ev6AngleServo'] == 1 and params.values['SteerSpeedBands'] is True
  with pytest.raises(SetupError, match='invalid_selection'):
    write(params, {'Ev6AngleServo': 2})


@pytest.mark.parametrize('params', [saved(brand='toyota'), Params()])
def test_other_brands_have_no_steering_settings(params):
  assert steering.summary(params) == {'supported': False}
  with pytest.raises(SetupError, match='invalid_selection'):
    write(params, {'SteerActuatorDelay': 20})


def test_angle_steered_cars_do_not_get_torque_settings():
  names = steering.describe(saved(flags=ADAS | HyundaiFlags.ANGLE_CONTROL, control='angle'))[0]
  assert not {'Ev6AngleServo', 'Ev6ServoLearning', 'SteerSpeedBands', 'CustomSteerMax', 'CustomSteerDeltaUp'} & set(names)
  assert 'SteerActuatorDelay' in names


@pytest.mark.parametrize('body', [{'CustomSteerMax': 500}, {'LatSmoothSec': 0}, {'Ev6ServoLearningReset': 0}, {'SteerSpeedBands': True}, {'NNFF': 1}])
def test_values_outside_the_list_are_refused(body):
  with pytest.raises(SetupError, match='invalid_selection'):
    write(saved(), body)


def test_nothing_is_written_while_driving():
  def refuse():
    raise SetupError('park_required')
  params = saved()
  with pytest.raises(SetupError, match='park_required'):
    write(params, {'Ev6AngleServo': 1}, refuse)
  assert 'Ev6AngleServo' not in params.values


def test_ranges_match_the_full_settings_page():
  root = Path(__file__).resolve().parents[3]
  catalog = {p['name']: p for p in json.loads((root / 'carrot_settings.json').read_text(encoding='utf-8'))['params']}
  for key, values in steering.NUMBERS.items():
    assert (values[0], values[-1]) == (catalog[key]['min'], catalog[key]['max']), key


def bands(params, values, guard=lambda: None):
  return steering.change_bands(params, {'values': values}, guard, lambda *row: None)


class BandParams(Params):
  def put(self, key, value):
    self.values[key] = value


def test_speed_bands_are_saved_whole_and_can_be_reset():
  params = BandParams(CarParamsPersistent=saved().values['CarParamsPersistent'])
  shown = steering.summary(params)['bands']
  assert shown['speeds'] == [25, 28, 32, 35, 38, 40] and shown['values'] == shown['defaults']
  values = {name: list(row) for name, row in shown['values'].items()}
  values['maximum'][2] = 340
  assert bands(params, values) and not bands(params, values)
  assert steering.summary(params)['bands']['values']['maximum'][2] == 340
  for bad in ({}, values | {'maximum': [500] * 6}, values | {'up': [2] * 5}, {**values, 'other': 1}, [], values | {'down': [True] * 6}):
    with pytest.raises(SetupError, match='invalid_selection'):
      bands(params, bad)
  assert bands(params, None) and steering.summary(params)['bands']['values'] == shown['defaults']


def test_speed_bands_are_for_canfd_torque_only_and_parked():
  def refuse():
    raise SetupError('park_required')
  params = BandParams(CarParamsPersistent=saved().values['CarParamsPersistent'])
  values = steering.summary(params)['bands']['values'] | {'down': (3,) * 6}
  with pytest.raises(SetupError, match='park_required'):
    bands(params, {name: list(row) for name, row in values.items()}, refuse)
  for other in (saved(brand='toyota'), saved(flags=ADAS | HyundaiFlags.ANGLE_CONTROL, control='angle')):
    with pytest.raises(SetupError, match='invalid_selection'):
      bands(other, None)
