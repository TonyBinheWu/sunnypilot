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


def highway(monkeypatch, frames=200, limit=110, change=None, exp=True):
  """An empty highway on which the model is content with 25 m/s. Returns the planner, the inputs and the last plan."""
  pl, sm = scenario(monkeypatch)
  sm['selfdriveState'].experimentalMode = exp
  sm['carrotMan'].nRoadLimitSpeed = limit
  sm['modelV2'].action.desiredAcceleration = 0.
  for _ in range(frames):
    advance(sm)
    if change is not None:
      change(sm)
    plan = publish(pl, sm).longitudinalPlan
  return pl, sm, plan


@pytest.mark.parametrize('exp', [True, False])
def test_returns_to_the_set_speed_on_an_empty_highway(monkeypatch, exp):
  pl, sm, plan = highway(monkeypatch, exp=exp)
  assert .35 < plan.aTarget < .65 and plan.speedConstraint == 'cruiseRamp'
  # Gently, and given up at once when the model wants to slow down
  sm['modelV2'].action.desiredAcceleration = -.4
  advance(sm)
  assert publish(pl, sm).longitudinalPlan.aTarget < -.3
  sm['modelV2'].action.desiredAcceleration = 0.
  previous = None
  for _ in range(39):
    advance(sm)
    assert publish(pl, sm).longitudinalPlan.speedConstraint == 'e2e'
  for _ in range(20):
    advance(sm)
    target = publish(pl, sm).longitudinalPlan.aTarget
    assert previous is None or target - previous < .03
    previous = target


def test_never_above_the_posted_limit_or_the_shown_set_speed(monkeypatch):
  def fast(sm):
    sm['carState'].vEgo = 30.8
  assert highway(monkeypatch, change=fast)[0].model_step == 0.
  def shown(sm):  # 110 in the cluster are 104 km/h
    sm['carState'].vEgo, sm['carState'].vCluRatio = 29.1, .945
  assert highway(monkeypatch, change=shown)[0].model_step == 0.


def test_a_road_report_just_after_the_model_counts(monkeypatch):
  def later(sm):
    sm.logMonoTime['carrotMan'] += 30_000_000
  assert highway(monkeypatch, change=later)[0].model_step > 0.
  def old(sm):
    sm.logMonoTime['carrotMan'] -= 3_000_000_000
  assert highway(monkeypatch, change=old)[0].model_step == 0.


def lead(distance, speed, accel=0.):
  def change(sm):
    o = sm['radarState'].leadOne
    o.status, o.dRel, o.vRel, o.vLead, o.vLeadK, o.aLeadK, o.modelProb = True, distance, speed, 25. + speed, 25. + speed, accel, .9
  return change


def model(**values):
  def change(sm):
    m = sm['modelV2']
    for key, value in values.items():
      if key == 'gas':
        m.meta.disengagePredictions.gasPressProbs = [value] * 2
      elif key == 'brake':
        m.meta.disengagePredictions.brakePressProbs = [value] * 2
      elif key == 'end':
        m.velocity.x = [25.] * (len(m.position.t) - 1) + [value]
      elif key == 'yaw':
        m.orientationRate.z = [value] * len(m.position.t)
      elif key == 'accel':
        m.action.desiredAcceleration = value
      else:
        m.action.shouldStop = value
  return change


@pytest.mark.parametrize('case', [lead(110., -3.), lead(38., 0.), lead(90., 0., -1.), model(accel=-.2), model(stop=True), model(gas=.5), model(brake=.2),
                                  model(end=20.), model(yaw=.08)])
def test_the_model_and_leads_keep_the_last_word(monkeypatch, case):
  pl, _, plan = highway(monkeypatch, change=case)
  assert pl.model_step == 0. and plan.speedConstraint != 'cruiseRamp'


@pytest.mark.parametrize('limit', [0, 30, 80, 200])
def test_only_where_the_map_knows_a_highway(monkeypatch, limit):
  assert highway(monkeypatch, limit=limit)[0].model_step == 0.


def test_follows_a_lead_that_drives_away(monkeypatch):
  assert highway(monkeypatch, change=lead(100., 2.))[0].model_step > 0.
