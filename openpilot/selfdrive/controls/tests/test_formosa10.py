from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.cereal import car, log
from openpilot.common.driving_planner import FORMOSA_10, SUNNY_BLENDED, active_planner_mode, selected_sunny_mode
from openpilot.selfdrive.controls.lib import upstream_planner
from openpilot.selfdrive.controls.lib.sunny_cruise_planner import make_longitudinal_planner
from openpilot.selfdrive.controls.tests.test_sunny_cruise_planner import advance
from openpilot.selfdrive.controls.tests.test_sunny_planner import highway_inputs


def scenario(monkeypatch, signs=False):
  monkeypatch.setattr(upstream_planner, 'Params', lambda: NS(get_bool=lambda k: k in (
    'IsMetric', 'DynamicExperimentalControl', 'SunnyVisionCurve', 'SunnyMapCurve', 'SunnySpeedLimit') or (signs and k == 'FormosaCameraLimit')))
  cp = car.CarParams.new_message()
  cp.openpilotLongitudinalControl = True
  cp.vEgoStopping, cp.longitudinalActuatorDelay = .3, .5
  cp.drivingPlannerMode = selected_sunny_mode(cp, 3)
  assert active_planner_mode(cp, None) == FORMOSA_10
  planner = make_longitudinal_planner(cp, init_v=25.)
  sm = highway_inputs()
  sm.valid = {}
  cs = sm['carState']
  cs.gearShifter, cs.leftBlinker, cs.rightBlinker = 'drive', False, False
  sm['selfdriveState'].experimentalMode = False
  for lead in sm['modelV2'].init('leadsV3', 2):
    lead.x, lead.y, lead.v, lead.a = [120.], [0.], [25.], [0.] * 6
  return planner, sm


def publish(planner, sm):
  planner.update(sm)
  out = {}
  planner.publish(sm, NS(send=out.__setitem__))
  return out['longitudinalPlan']


@pytest.mark.parametrize('field', ['passive', 'dashcamOnly', 'openpilotLongitudinalControl'])
def test_not_available_with_stock_or_passive(field):
  cp = car.CarParams.new_message()
  cp.openpilotLongitudinalControl = True
  setattr(cp, field, field != 'openpilotLongitudinalControl')
  assert selected_sunny_mode(cp, 3) == SUNNY_BLENDED


def test_v1_always_compares_with_model_and_stops(monkeypatch):
  pl, sm = scenario(monkeypatch)
  assert pl.signs is None
  for exp in [False, True]:
    sm['selfdriveState'].experimentalMode = exp
    advance(sm)
    sm['modelV2'].position.x = [24. * t for t in sm['modelV2'].position.t]
    sm['modelV2'].action.desiredAcceleration = -1.2
    result = publish(pl, sm)
    plan = result.longitudinalPlan
    assert result.valid and plan.plannerProfile == 'formosa10' and plan.longitudinalMode == 'autospeed'
    assert plan.longitudinalPlanSource == 'e2e' and plan.aTarget == pytest.approx(-1.2)
    assert plan.cruiseTarget == 110. and pl.dec is None
    advance(sm)
    sm['modelV2'].action.desiredAcceleration, sm['modelV2'].action.shouldStop = .5, True
    plan = publish(pl, sm).longitudinalPlan
    assert plan.shouldStop and plan.aTarget <= 0.
    sm['modelV2'].action.shouldStop = False


def test_curve_applied_once_and_accel_boost_gated(monkeypatch):
  pl, sm = scenario(monkeypatch)
  md = sm['modelV2']
  md.action.desiredAcceleration = .15
  for _ in range(40):
    advance(sm)
    md.position.x = [28. * t for t in md.position.t]
    plan = publish(pl, sm).longitudinalPlan
  assert .27 < plan.aTarget <= .316
  md.orientationRate.z = [.15] * len(md.position.t)
  for step in range(1, 25):
    advance(sm)
    plan = publish(pl, sm).longitudinalPlan
    assert pl.curve_speed.accel_offset == pytest.approx(-min(.025 * step, .5))
  assert plan.aTarget == pytest.approx(-.35)
  assert plan.speedConstraint == 'e2eCurve'


@pytest.mark.parametrize('fault', ['old', 'can', 'lead', 'solver', 'timestamp'])
def test_bad_input_never_silently_changes_profile(monkeypatch, fault):
  pl, sm = scenario(monkeypatch)
  advance(sm)
  assert publish(pl, sm).valid
  advance(sm)
  if fault == 'old':
    sm['radarState'].mdMonoTime -= 200_000_000
  elif fault == 'can':
    sm['radarState'].radarErrors.canError = True
  elif fault == 'lead':
    sm['modelV2'].leadsV3[0].a = [0.] * 5 + [np.nan]
  elif fault == 'timestamp':
    sm['modelV2'].timestampEof -= 50_000_000
  else:
    monkeypatch.setattr(pl.mpc, 'update', lambda *a, **kw: setattr(pl.mpc, 'solution_status', 1))
  result = publish(pl, sm)
  assert not result.valid and result.longitudinalPlan.plannerProfile == 'formosa10'


def test_model_lead_projection_falls_back_under_hard_braking(monkeypatch):
  pl, sm = scenario(monkeypatch)
  mpc = pl.mpc
  mpc.set_cur_state(25., 0.)
  lead = sm['radarState'].leadOne
  lead.status, lead.dRel, lead.vLead, lead.aLeadK, lead.modelProb = True, 100., 25., 0., .95
  md = sm['modelV2'].leadsV3[0]
  md.a = [0., -2., -2., -2., -2., -2.]
  assert mpc.process_lead(lead, md)[-1, 0] < mpc.process_lead(lead)[-1, 0]
  lead.modelProb = .5
  np.testing.assert_allclose(mpc.process_lead(lead, md), mpc.process_lead(lead))
  lead.dRel, lead.vLead, lead.aLeadK, lead.modelProb = 18., 10., -4., .95
  md.a = [2.] * 6
  assert np.all(mpc.process_lead(lead, md)[:, 0] <= mpc.process_lead(lead)[:, 0] + 1e-6)


def observation(pl, sm, i, kph=80, diameter=None):
  for _ in range(3):
    advance(sm)
    assert publish(pl, sm).valid
  advance(sm)
  stamp = sm.logMonoTime['modelV2']
  sign = log.Event.new_message().init('cameraSpeedSign')
  sign.timestampEof, sign.frameId, sign.limitKph = stamp - 80_000_000, i, kph
  sign.x, sign.y, sign.diameter = 100., 120., diameter or (50. + 5. * i)
  sm['cameraSpeedSign'] = sign
  sm.logMonoTime['cameraSpeedSign'] = stamp - 40_000_000
  sm.valid['cameraSpeedSign'] = True


def test_repeated_approaching_sign_lowers_only_plan(monkeypatch):
  pl, sm = scenario(monkeypatch, True)
  for i in range(9):
    observation(pl, sm, i, 80 if i < 4 else 100)
    plan = publish(pl, sm).longitudinalPlan
    assert plan.cameraLimitKph == (0 if i < 3 else 80)
    assert sm['carState'].vCruise == 110.
    if i >= 3:
      assert plan.cruiseTarget == 80 and plan.aTarget <= 0.
  sm['controlsState'].longControlState = upstream_planner.LongCtrlState.off
  advance(sm)
  assert publish(pl, sm).longitudinalPlan.cameraLimitKph == 80
  sm['controlsState'].longControlState = upstream_planner.LongCtrlState.pid
  sm['carState'].vCruise = 95.
  advance(sm)
  assert publish(pl, sm).longitudinalPlan.cruiseTarget == 80.
  sm['carState'].vCruise = 100.
  advance(sm)
  assert publish(pl, sm).longitudinalPlan.cruiseTarget == 80.
  sm['carState'].vCruise = 75.
  advance(sm)
  assert publish(pl, sm).longitudinalPlan.cameraLimitKph == 0


@pytest.mark.parametrize('case', ['static', 'duplicate', 'ambiguous', 'higher', 'stale', 'invalid', 'turn'])
def test_no_unconfirmed_cap(monkeypatch, case):
  pl, sm = scenario(monkeypatch, True)
  for i in range(8):
    observation(pl, sm, 1 if case == 'duplicate' else i, 120 if case == 'higher' else 80, 50. if case == 'static' else None)
    if case == 'stale':
      sm['cameraSpeedSign'].timestampEof -= 500_000_000
    if case == 'ambiguous' and i % 2:
      sm['cameraSpeedSign'].limitKph = 0
    sm.valid['cameraSpeedSign'] = case != 'invalid'
    sm['carState'].leftBlinker = case == 'turn'
    assert publish(pl, sm).longitudinalPlan.cameraLimitKph == 0


def test_corner_support_must_match_same_vision_object(monkeypatch):
  from openpilot.selfdrive.controls.lib.upstream_mpc.long_mpc import matched_prediction
  _, sm = scenario(monkeypatch)
  model, lead = sm['modelV2'], sm['radarState'].leadTwo
  lead.status, lead.dRel, lead.yRel, lead.vLead, lead.modelProb = True, 24., 0., 17., .95
  model.leadsV3[0].prob, model.leadsV3[1].prob = .95, .95
  assert matched_prediction(model, lead) is None
  model.leadsV3[0].x, model.leadsV3[0].v = [25.52], [17.]
  assert matched_prediction(model, lead).x[0] == pytest.approx(25.52)
  model.leadsV3[0].y = [3.5]
  assert matched_prediction(model, lead) is None
