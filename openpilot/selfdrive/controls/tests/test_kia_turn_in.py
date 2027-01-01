"""Run both turn directions through registered Kia parameters and state_control."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from opendbc.car import gen_empty_fingerprint
from opendbc.car.hyundai import interface, hyundaicanfd
from opendbc.car.hyundai.phase1 import KIA_TURN_PLATFORMS, kia_turn_enabled, phase1_enabled
from opendbc.car.hyundai.values import CAR, HyundaiFlags, uses_ev6_adas_torque
from openpilot.selfdrive.controls.lib import latcontrol_torque
from openpilot.selfdrive.controls.lib.drive_helpers import clip_curvature
from openpilot.selfdrive.controls.tests.test_lateral_startup_control import control_fixture


KIA = tuple(c for c in CAR if c.name.startswith('KIA_'))
HIGH_MIN = {CAR.KIA_NIRO_PHEV, CAR.KIA_OPTIMA_G4}
FD = tuple(c for c in KIA if c.config.flags & HyundaiFlags.CANFD)


def test_exact_kia_scope():
  assert set(KIA) - HIGH_MIN == KIA_TURN_PLATFORMS
  params = NS(get_bool=lambda _: True)
  for c in CAR:
    cp = NS(brand='hyundai', carFingerprint=c, dashcamOnly=False, notCar=False, steerControlType='torque', minSteerSpeed=0.)
    assert kia_turn_enabled(cp, params) == (c in KIA_TURN_PLATFORMS)
    cp.dashcamOnly = True
    assert not kia_turn_enabled(cp, params)


@pytest.mark.parametrize('platform,harness', [(c, 0) for c in KIA] + [(c, 1) for c in FD])
@pytest.mark.parametrize('sign', [-1, 1])
def test_registered_kia_turn_in(monkeypatch, platform, harness, sign):
  values = {'CanfdHDA2': harness}
  settings = NS(get_int=lambda k: int(values.get(k, 0)), get_bool=lambda k: bool(values.get(k, False)),
                get_float=lambda k: float(values.get(k, 0)))
  for module in (interface, hyundaicanfd, latcontrol_torque):
    monkeypatch.setattr(module, 'Params', lambda: settings)
  fp = gen_empty_fingerprint()
  if harness:
    fp[2].update({0x50: 16, 0x2a4: 24})
  cp = interface.CarInterface.get_params(platform, fp, [], False, False, False)
  assert bool(cp.flags & HyundaiFlags.CANFD_HDA2) == bool(harness)
  assert cp.steerControlType == ('angle' if cp.flags & HyundaiFlags.ANGLE_CONTROL else 'torque')
  assert cp.maxLateralAccel > 0
  assert (cp.minSteerSpeed >= 30 / 3.6) == (platform in HIGH_MIN)
  if platform == CAR.KIA_EV6:
    assert cp.steerControlType == 'torque'
    assert uses_ev6_adas_torque(cp) == bool(harness)
  run_turn(cp, platform, sign, settings, values)


def run_turn(cp, platform, sign, settings, values):
  before = cp.to_dict()
  traces = []
  profiles = [(False, False), (True, False)]
  if platform == CAR.KIA_EV6:
    profiles.extend([(False, True), (True, True)])
  for enabled, phase1 in profiles:
    values['HkgPhase1Assist'] = phase1
    values['KiaTurnInAssist'] = enabled
    assert phase1_enabled(cp, settings) == phase1
    controller, step = control_fixture(phase1=phase1, cp_override=cp.as_reader(), clock=NS(monotonic=lambda: now))
    controller.kia_turn_enabled = kia_turn_enabled(cp, settings)
    controller.lateral_startup.ready = controller.lateral_started = True
    controller.desired_curvature = sign * .019
    cs, model = controller.sm['carState'], controller.sm['modelV2']
    cs.steeringAngleDeg = 0.
    cs.vEgo = cs.vEgoRaw = 5.
    cs.wheelSpeeds = dict.fromkeys(('fl', 'fr', 'rl', 'rr'), 5.)
    model.meta.desire = 'turnRight' if sign > 0 else 'turnLeft'
    model.actionModelSource = 'internal'
    model.velocity.x = [5.] * 33
    model.orientationRate.z = [sign * .25] * 33
    trace = []
    for i in range(40):
      now = 1 + i * .01
      model.frameId = 1 + i // 5
      controller.sm.recv_time['modelV2'] = 1 + (i // 5) * .05
      model.action.desiredCurvature = sign * (.022 + (i // 5) * .003)
      previous = controller.desired_curvature
      cc = step()[0]
      assert cc.latActive == (platform not in HIGH_MIN)
      assert np.isfinite([cc.actuators.curvature, cc.actuators.torque, cc.actuators.steeringAngleDeg]).all()
      if cc.latActive:
        actual = controller.desired_curvature
        # No further than what the model asks for, or its own way in a moment: .25 rad/s at 5 m/s
        assert 0 < sign * actual <= max(abs(model.action.desiredCurvature), .05)
        assert clip_curvature(5., previous, actual, 0.)[0] == pytest.approx(actual, abs=1e-12)
      trace.append(sign * cc.actuators.curvature)
    traces.append(trace)
    assert bool(controller.turn_in.weight) == ((enabled or phase1) and platform not in HIGH_MIN)
    controller.hkg_phase1_enabled = False
    controller.kia_turn_enabled = False
    step()
    assert controller.turn_in.frame is None
    assert cp.to_dict() == before
  if platform == CAR.KIA_EV6:
    assert traces[2] == traces[3]
  if platform in HIGH_MIN:
    assert traces[0] == traces[1]
  else:
    assert traces[0][:11] == traces[1][:11]
    assert traces[1][-1] > traces[0][-1]
