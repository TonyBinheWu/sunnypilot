import math

import pytest

from opendbc.car.hyundai.values import CAR, HyundaiFlags
from openpilot.selfdrive.controls.lib import ev6_angle_servo, ev6_highway_damping
from openpilot.selfdrive.controls.lib.latcontrol_torque import EV6_CAMERA_SERVO_FLAGS
from openpilot.selfdrive.controls.tests.test_low_speed_steer_reserve import make_controller


def fixture(monkeypatch, *, enabled=True, speed=12., platform=CAR.KIA_EV6, flags=EV6_CAMERA_SERVO_FLAGS):
  monkeypatch.setattr(ev6_angle_servo, 'enabled', lambda: enabled)
  monkeypatch.setattr(ev6_angle_servo, 'blend_speeds', lambda: ev6_angle_servo.BLEND_SPEEDS)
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
