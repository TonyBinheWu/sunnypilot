"""Fixed model inputs only. No CAN, EPS, map or live camera access."""
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib.drive_helpers import clip_curvature, MAX_LATERAL_JERK
from openpilot.selfdrive.controls.lib.hkg_phase1 import TurnInResponse, low_speed_response_tau, smooth_curvature
from openpilot.selfdrive.controls.tests.test_lateral_startup_control import control_fixture


def inputs(speed=5., sign=1):
  cs = NS(vEgo=speed, standstill=False, brakePressed=False, leftBlinker=False, rightBlinker=False)
  m = NS(frameId=1, action=NS(desiredCurvature=sign * .05), actionModelSource='internal', actionModelId='small',
         meta=NS(laneChangeState='off', desire='turnRight' if sign > 0 else 'turnLeft'),
         orientationRate=NS(z=[sign * .05 * speed] * 33), velocity=NS(x=[speed] * 33))
  return cs, m


def trace(speed, sign, enabled):
  cs, model = inputs(speed, sign)
  response = TurnInResponse()
  previous, rows = 0., []
  for i in range(300):
    model.frameId = i // 5
    t = model.frameId * .05
    target = sign * .055 * (.5 - .5 * np.cos(np.pi * min(t, 1., max(0., 2.5 - t))))
    model.action.desiredCurvature = target
    model.orientationRate.z = [target * speed] * 33
    tau = low_speed_response_tau(target, previous, speed, .1)
    if enabled:
      tau = response.update(model, cs, previous, tau, 1 + t, 1 + i * .01)
    value = smooth_curvature(target, previous, speed, .01, tau)
    previous = clip_curvature(speed, previous, value, 0.)[0]
    rows.append((target, previous, response.weight))
  return np.array(rows).T


@pytest.mark.parametrize('speed', [3., 5., 6., 7.5])
@pytest.mark.parametrize('sign', [-1, 1])
def test_turn_entry_and_release(speed, sign):
  target, baseline, _ = trace(speed, sign, False)
  _, result, weights = trace(speed, sign, True)
  assert np.mean(abs(target - result)[:100]) < np.mean(abs(target - baseline)[:100])
  assert np.all(abs(result[:100]) <= abs(target[:100]))
  assert np.max(abs(np.diff(result))) <= np.max(abs(np.diff(baseline))) + 1e-12
  assert np.max(abs(np.diff(result))) * 100 * speed**2 <= MAX_LATERAL_JERK + 1e-9
  assert max(weights[155:]) == 0 and abs(result[-1]) < .0001
  assert np.all(np.diff(sign * result[155:]) <= 0)


@pytest.mark.parametrize('fault', ['counter', 'short', 'zero', 'nan', 'fast', 'creep', 'reverse', 'unwind', 'brake',
                                   'stale', 'blink', 'desire', 'change', 'jump', 'restart', 'source', 'model', 'lat2v', 'no_clock', 'slow'])
def test_new_evidence_required_after_veto(fault):
  cs, m = inputs()
  response = TurnInResponse()
  for frame in range(1, 7):
    m.frameId = frame
    stamp = frame * .05
    assert response.update(m, cs, .02, .06, stamp, stamp) == .06
    for i in range(1, 5):
      tau = response.update(m, cs, .02, .06, stamp, stamp + i * .01)
      assert .036 - 1e-9 <= tau <= .06
      if frame < 3:
        assert tau == .06
  assert tau == pytest.approx(.036)
  previous, m.frameId, stamp, now = .02, 7, .35, .35
  if fault == 'counter':
    m.orientationRate.z[7] *= -1
  if fault == 'short':
    m.orientationRate.z.pop()
  if fault == 'zero':
    m.velocity.x[5] = 0.
  if fault == 'nan':
    m.orientationRate.z[9] = np.nan
  if fault == 'fast':
    cs.vEgo = 30 / 3.6
  if fault == 'creep':
    cs.vEgo = 1.
  if fault == 'reverse':
    previous = -.01
  if fault == 'unwind':
    previous = .06
  if fault == 'brake':
    cs.brakePressed = True
  if fault == 'stale':
    now = .46
  if fault == 'blink':
    cs.leftBlinker = True
  if fault == 'desire':
    m.meta.desire = 'none'
  if fault == 'change':
    m.meta.laneChangeState = 'laneChangeStarting'
  if fault == 'jump':
    m.frameId = 9
  if fault == 'restart':
    m.frameId = 0
  if fault == 'source':
    m.actionModelSource = 'usbGpu'
  if fault == 'model':
    m.actionModelId = 'other'
  if fault == 'lat2v':
    m.actionModelId = 'lat2v'
  if fault == 'no_clock':
    stamp = float('nan')
  if fault == 'slow':
    stamp = now = .51
  assert response.update(m, cs, previous, .06, stamp, now) == .06
  assert response.count <= 1 and not response.weight


@pytest.mark.parametrize('veto', ['steeringPressed', 'steerFaultTemporary', 'canTimeout', 'canValid', 'safety', 'off', 'stale', 'upstream'])
def test_complete_loop_drops_extra_response(veto):
  control, step = control_fixture(phase1=True, clock=NS(monotonic=lambda: now))
  control.lateral_startup.ready = control.lateral_started = True
  control.desired_curvature = .019
  cs, model = control.sm['carState'], control.sm['modelV2']
  cs.vEgo = cs.vEgoRaw = 5.
  model.meta.desire = 'turnRight'
  model.actionModelSource = 'internal'
  model.velocity.x = [5.] * 33
  model.orientationRate.z = [.25] * 33
  for i in range(25):
    now = 1 + i * .01
    model.frameId = 1 + i // 5
    control.sm.recv_time['modelV2'] = 1 + (i // 5) * .05
    model.action.desiredCurvature = .022 + (i // 5) * .004
    assert step()[0].latActive
  assert control.steering_influence.startswith('hkgTurnIn')
  if veto == 'safety':
    control.steer_limited_by_safety = True
  elif veto == 'off':
    control.hkg_phase1_enabled = False
  elif veto == 'stale':
    control.sm.recv_time['modelV2'] -= 1.
  elif veto == 'upstream':
    control.sm['longitudinalPlan'].plannerProfile = 'upstream'
  else:
    setattr(cs, veto, veto != 'canValid')
  step()
  assert not control.turn_in.weight and control.turn_in.frame is None
