import math

import pytest

from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.selfdrive.controls.lib import ev6_angle_servo, ev6_highway_damping, ev6_servo_learning, hkg_servo
from openpilot.selfdrive.controls.tests.test_low_speed_steer_reserve import make_controller

EV6_CAMERA_SERVO_FLAGS = HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2 | HyundaiFlags.CAMERA_SCC
EV6_ADAS_FLAGS = HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2


def fixture(monkeypatch, *, enabled=True, live=None, speed=12., platform=CAR.KIA_EV6, flags=EV6_CAMERA_SERVO_FLAGS):
  monkeypatch.setattr(ev6_angle_servo, 'read_mode', lambda params: ev6_angle_servo.TO_125 if enabled else ev6_angle_servo.OFF)
  monkeypatch.setattr(ev6_servo_learning, 'live_stiffness', lambda params, name='', bands=None, **kwargs: live)
  monkeypatch.setattr(ev6_highway_damping, 'enabled', lambda: False)
  lac, cs, vm, params, cc, settings = make_controller(monkeypatch, False, platform, flags=flags)
  cs.vEgo = speed
  vm.get_steer_from_curvature = lambda curvature, *_: curvature * 45.
  return lac, cs, vm, params, cc, settings


def torque(config, curvature=.003, *, active=True, limited=False):
  lac, cs, vm, params, cc, _ = config
  steer, _, state = lac.update(active, cs, vm, params, limited, curvature, cc, limited)
  assert steer == pytest.approx(state.output, abs=1e-6)
  return steer


@pytest.mark.parametrize('platform,flags', [
  (CAR.KIA_EV6, EV6_ADAS_FLAGS),
  (CAR.KIA_EV6, EV6_CAMERA_SERVO_FLAGS),
  (CAR.KIA_EV6, HyundaiFlags.CANFD | HyundaiFlags.CAMERA_SCC),
  (CAR.HYUNDAI_IONIQ_5, EV6_CAMERA_SERVO_FLAGS),
  (CAR.KIA_SORENTO_2024, EV6_CAMERA_SERVO_FLAGS),
])
def test_servo_is_open_to_torque_steered_hkg(monkeypatch, platform, flags):
  controller = fixture(monkeypatch, platform=platform, flags=flags)[0]
  assert controller.angle_servo is not None
  ev6 = platform == CAR.KIA_EV6
  assert (controller.angle_servo.tables is ev6_angle_servo.EV6_TABLES) == ev6
  # Only the EV6 may go beyond 85 km/h
  assert controller.angle_servo_speeds == (ev6_angle_servo.BLEND_SPEEDS if ev6 else ev6_angle_servo.BLEND_SPEEDS_85)
  config = fixture(monkeypatch, platform=platform, flags=flags)
  assert all(math.isfinite(v) and abs(v) <= 1. for v in (torque(config, .3) for _ in range(90)))
  assert fixture(monkeypatch, enabled=False, platform=platform, flags=flags)[0].angle_servo is None
  assert fixture(monkeypatch, platform=platform, flags=flags | HyundaiFlags.ANGLE_CONTROL)[0].angle_servo is None


def car_params(platform, flags=0, **changes):
  from opendbc.car import structs
  from opendbc.car.interfaces import get_torque_params
  config, tune = platform.config, get_torque_params()[platform]
  cp = structs.CarParams(brand='hyundai', carFingerprint=platform, flags=int(config.flags | flags), steerControlType='torque',
                         wheelbase=config.specs.wheelbase, steerRatio=config.specs.steerRatio)
  cp.lateralTuning.init('torque')
  cp.lateralTuning.torque.latAccelFactor = tune['LAT_ACCEL_FACTOR']
  for key, value in changes.items():
    setattr(cp, key, value)
  return cp


def test_tables_follow_the_car_and_its_can_limit():
  ev6 = car_params(CAR.KIA_EV6, EV6_ADAS_FLAGS)
  assert hkg_servo.tables(ev6, Store()) is ev6_angle_servo.EV6_TABLES
  assert hkg_servo.name(ev6) == 'adas' and hkg_servo.name(car_params(CAR.KIA_EV6, EV6_CAMERA_SERVO_FLAGS)) == ''

  # The same car with another badge needs the torque of the EV6, whatever the share of the CAN limit it is sent as
  twin = car_params(CAR.KIA_SORENTO_2024, wheelbase=CAR.KIA_EV6.config.specs.wheelbase, steerRatio=CAR.KIA_EV6.config.specs.steerRatio)
  twin.lateralTuning.torque.latAccelFactor = 3.2
  assert hkg_servo.tables(twin, Store(SteerSpeedBands=True)).stiffness == pytest.approx(ev6_angle_servo.STIFFNESS)
  plain = hkg_servo.tables(twin, Store())
  assert plain.stiffness[0] == pytest.approx(ev6_angle_servo.STIFFNESS[0] * 384 / 270)
  assert plain.stiffness[-1] == pytest.approx(ev6_angle_servo.STIFFNESS[-1] * 330 / 270)
  assert plain.roll[-1] == pytest.approx(2 * 330 / 270) and plain.gain[-1] == pytest.approx(330 / 270)

  # A lower limit set for a speed needs a larger share of it, on the EV6 as well
  import json
  from opendbc.car.hyundai import kia_taco2
  half = Store(SteerSpeedBands=True, SteerSpeedBandValues=json.dumps(kia_taco2.DEFAULT_TUNE._asdict() | {'maximum': [192] * 6}))
  assert hkg_servo.tables(ev6, half).stiffness[0] == pytest.approx(2 * ev6_angle_servo.STIFFNESS[0])
  assert hkg_servo.tables(ev6, half).gain[0] == pytest.approx(2)

  # Less grip per torque: every table grows with it
  twin.lateralTuning.torque.latAccelFactor = 2.5
  weaker = hkg_servo.tables(twin, Store())
  assert weaker.friction[3] / plain.friction[3] == pytest.approx(3.2 / 2.5)


@pytest.mark.parametrize('changes', [{'brand': 'toyota'}, {'passive': True}, {'dashcamOnly': True}, {'steerControlType': 'angle'},
                                     {'steerRatio': 0.}, {'steerRatio': 60.}, {'wheelbase': math.nan}])
def test_other_cars_do_not_get_the_servo(changes):
  assert hkg_servo.supported(car_params(CAR.KIA_SORENTO_2024))
  cp = car_params(CAR.KIA_SORENTO_2024, **changes)
  assert not hkg_servo.supported(cp) and hkg_servo.mode(cp, Store(Ev6AngleServo=2)) == ev6_angle_servo.OFF


def test_every_platform_is_scaled_within_bounds_or_left_out():
  for platform in CAR:
    try:
      cp = car_params(platform)
    except KeyError:
      continue
    if not hkg_servo.supported(cp):
      continue
    for row in hkg_servo.tables(cp, Store()):
      assert len(row) == len(ev6_angle_servo.SPEEDS) and all(math.isfinite(v) and v > 0 for v in row)
    assert max(hkg_servo.tables(cp, Store()).gain) <= hkg_servo.HIGHEST * 384 / 270


def test_learned_data_belongs_to_one_car(tmp_path):
  sorento = car_params(CAR.KIA_SORENTO_2024)
  params, tables = Store(), hkg_servo.tables(sorento, Store())
  ev6_file = ev6_servo_learning.state_file(params)
  own_file = ev6_servo_learning.state_file(params, hkg_servo.name(sorento))
  assert ev6_file == ev6_servo_learning.STATE_FILE and own_file.endswith('_kia_sorento_2024.json')
  state = ev6_servo_learning.new_state()
  assert ev6_servo_learning.valid(state) and not ev6_servo_learning.valid(state, tables)
  assert ev6_servo_learning.valid(ev6_servo_learning.new_state(tables), tables)


def test_servo_blends_and_preserves_torque_bounds(monkeypatch):
  off = fixture(monkeypatch, enabled=False)
  on = fixture(monkeypatch)
  original = torque(off)
  first = torque(on)
  assert abs(first - original) < .02
  trace = [torque(on) for _ in range(90)]
  assert trace[-1] < 0 and trace[-1] != pytest.approx(original)
  for curvature in [-.3, .3]:
    assert all(math.isfinite(v) and abs(v) <= 1. for v in (torque(on, curvature) for _ in range(90)))
  assert torque(on, active=False) == 0.
  assert on[0].angle_servo_frames == 0


@pytest.mark.parametrize('setting', ['LateralTorqueCustom', 'LowSpeedSteerReserve'])
def test_servo_works_in_bends_next_to_a_custom_tune_which_keeps_the_highway(monkeypatch, setting):
  def trace(enabled, speed):
    config = fixture(monkeypatch, enabled=enabled, speed=speed / 3.6)
    config[-1].update({setting: 1, 'LateralTorqueKpV': 10, 'LateralTorqueKiV': 10, 'LateralTorqueKf': 100,
                       'LateralTorqueAccelFactor': 2500, 'LateralTorqueFriction': 100})
    config[0].params.get_float = config[0].params.get_int
    config[0].lateralTorqueCustom = config[-1].get('LateralTorqueCustom', 0)  # read when the controller starts
    return [torque(config) for _ in range(120)], config[0].angle_servo_frames
  for speed in (30, 55, 70):
    (on, frames), (off, _) = trace(True, speed), trace(False, speed)
    assert frames > 0 and on[-1] != pytest.approx(off[-1]), speed
  for speed in (75, 90, 110, 130):
    (on, frames), (off, _) = trace(True, speed), trace(False, speed)
    assert frames == 0 and on == off, speed


def test_speed_bands_replace_the_reserve(monkeypatch):
  monkeypatch.setattr(hkg_servo, 'bands', lambda CP, params: True)
  config = fixture(monkeypatch, speed=6.)
  config[-1]['LowSpeedSteerReserve'] = 1
  assert not config[0].reserve_supported
  assert all(abs(torque(config, .3)) <= 1. for _ in range(120)) and not config[0].reserve_enabled


@pytest.mark.parametrize('condition', ['driver', 'can', 'fault', 'speed'])
def test_servo_falls_back_to_existing_pid(monkeypatch, condition):
  off = fixture(monkeypatch, enabled=False)
  on = fixture(monkeypatch)
  for _ in range(70):
    torque(off)
    torque(on)
  for config in (off, on):
    cs = config[1]
    if condition == 'driver':
      cs.steeringPressed = True
    elif condition == 'can':
      cs.canValid = False
    elif condition == 'fault':
      cs.steerFaultTemporary = True
    else:
      cs.vEgo = 37.
  assert torque(on) == pytest.approx(torque(off))
  assert on[0].angle_servo_frames == 0


def test_safety_limits_keep_servo_integrator_frozen(monkeypatch):
  config = fixture(monkeypatch)
  for _ in range(90):
    torque(config, limited=True)
  servo = config[0].angle_servo
  assert servo.integral == 0.
  assert config[0].angle_servo_frames > 0
  for _ in range(50):
    torque(config)
  assert servo.integral != 0.


def test_learned_stiffness_reaches_the_servo_and_keeps_the_bounds(monkeypatch):
  class Learned:
    table = [k * 1.25 for k in ev6_angle_servo.STIFFNESS]

    def update(self):
      return self.table

  plain, learned = fixture(monkeypatch), fixture(monkeypatch, live=Learned())
  for _ in range(90):
    original, scaled = torque(plain), torque(learned)
  assert learned[0].angle_servo.stiffness == Learned.table
  assert plain[0].angle_servo.stiffness == ev6_angle_servo.STIFFNESS
  assert abs(original) < abs(scaled) <= 1.
  assert all(abs(torque(learned, curvature)) <= 1. for curvature in [-.3] * 60 + [.3] * 60)
  assert fixture(monkeypatch, enabled=False, live=Learned())[0].live_stiffness is None


class Store(dict):
  def put(self, key, value):
    self[key] = value

  def get_bool(self, key):
    return bool(self.get(key))

  def get_int(self, key):
    return int(self.get(key) or 0)


def test_switch_files_become_the_setting_once(monkeypatch, tmp_path):
  on, only_85 = tmp_path / 'on', tmp_path / '85'
  monkeypatch.setattr(ev6_angle_servo, 'SWITCH', str(on))
  monkeypatch.setattr(ev6_angle_servo, 'ONLY_TO_85', str(only_85))
  fresh = Store()
  ev6_angle_servo.migrate_switch(fresh)
  assert fresh == {'Ev6AngleServo': ev6_angle_servo.OFF}
  on.touch()
  only_85.touch()
  previous = Store()
  ev6_angle_servo.migrate_switch(previous)
  assert previous == {'Ev6AngleServo': ev6_angle_servo.TO_85}
  ev6_angle_servo.migrate_switch(fresh)
  assert fresh == {'Ev6AngleServo': ev6_angle_servo.OFF}  # a choice made on the web is kept


def test_learner_runs_only_for_the_car_that_asks_for_it(monkeypatch):
  from types import SimpleNamespace
  from openpilot.system.manager import process_config
  monkeypatch.setattr(process_config, 'PC', False)
  ev6, other = car_params(CAR.KIA_EV6), car_params(CAR.KIA_SORENTO_2024, steerControlType='angle')
  run = process_config.ev6_servo_learning
  assert not run(True, Store(), ev6)
  assert run(True, Store(Ev6ServoLearning=1), ev6) and not run(False, Store(Ev6ServoLearning=2), ev6)
  assert run(False, Store(Ev6ServoLearningReset=True), ev6)
  assert run(True, Store(Ev6ServoLearning=2), car_params(CAR.KIA_SORENTO_2024))
  assert not run(True, Store(Ev6ServoLearning=2, Ev6ServoLearningReset=True), other)
  assert not run(True, Store(Ev6ServoLearning=2), SimpleNamespace(brand='toyota'))
