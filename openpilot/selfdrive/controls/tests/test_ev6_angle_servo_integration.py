import math

import pytest

from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.selfdrive.controls.lib import ev6_angle_servo, ev6_highway_damping, ev6_servo_learning
from openpilot.selfdrive.controls.lib.latcontrol_torque import EV6_CAMERA_SERVO_FLAGS
from openpilot.selfdrive.controls.tests.test_low_speed_steer_reserve import make_controller


def fixture(monkeypatch, *, enabled=True, live=None, speed=12., platform=CAR.KIA_EV6, flags=EV6_CAMERA_SERVO_FLAGS):
  monkeypatch.setattr(ev6_angle_servo, 'read_mode', lambda params: ev6_angle_servo.TO_125 if enabled else ev6_angle_servo.OFF)
  monkeypatch.setattr(ev6_servo_learning, 'live_stiffness', lambda params: live)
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
  (CAR.KIA_EV6, HyundaiFlags.CANFD | HyundaiFlags.CANFD_HDA2),
  (CAR.KIA_EV6, HyundaiFlags.CANFD | HyundaiFlags.CAMERA_SCC),
  (CAR.KIA_EV6, EV6_CAMERA_SERVO_FLAGS | HyundaiFlags.ANGLE_CONTROL),
  (CAR.KIA_EV6_PE, EV6_CAMERA_SERVO_FLAGS),
  (CAR.HYUNDAI_IONIQ_5, EV6_CAMERA_SERVO_FLAGS),
])
def test_servo_requires_ev6_torque_camera_scc(monkeypatch, platform, flags):
  assert fixture(monkeypatch, platform=platform, flags=flags)[0].angle_servo is None
  assert fixture(monkeypatch, enabled=False)[0].angle_servo is None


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


def test_learner_runs_only_for_the_ev6_that_asks_for_it(monkeypatch):
  from types import SimpleNamespace
  from openpilot.system.manager import process_config
  monkeypatch.setattr(process_config, 'PC', False)
  ev6, other = SimpleNamespace(carFingerprint='KIA_EV6'), SimpleNamespace(carFingerprint='KIA_EV9')
  run = process_config.ev6_servo_learning
  assert not run(True, Store(), ev6)
  assert run(True, Store(Ev6ServoLearning=1), ev6) and not run(False, Store(Ev6ServoLearning=2), ev6)
  assert run(False, Store(Ev6ServoLearningReset=True), ev6)
  assert not run(True, Store(Ev6ServoLearning=2, Ev6ServoLearningReset=True), other)
