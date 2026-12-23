"""A model that briefly predicts driving backwards must not release the brakes (KIA_SORENTO_2024, 2026-12-23)."""
import math

import pytest

from openpilot.common.driving_planner import FORMOSA_10
from openpilot.selfdrive.controls.lib.sunny_cruise_planner import make_longitudinal_planner
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.tests.test_sunny_cruise_planner import advance, setup_planner

V_EGO = 7.4


@pytest.fixture(params=['fused', 'camera', 'formosa'])
def braking(request, monkeypatch):
  """Following at 27 km/h with a lead that has started to brake hard."""
  planner, sm = setup_planner(monkeypatch, camera=request.param == 'camera')
  if request.param == 'formosa':
    planner.CP.drivingPlannerMode = FORMOSA_10
    planner = make_longitudinal_planner(planner.CP)
  sm['carState'].vEgo, sm['carState'].vCruise = V_EGO, 50.
  sm['selfdriveState'].enabled = True
  sm['controlsState'].longControlState = LongCtrlState.pid
  sm['radarState'].leadOne.status = True

  def frame(end=None, *, gap=15., v_lead=4., accel=-.6):
    advance(sm)
    model, lead = sm['modelV2'], sm['radarState'].leadOne
    lead.dRel, lead.vLead, lead.aLeadK, lead.aLeadTau, lead.modelProb = gap, v_lead, -5., .3, 1.
    for obs in model.leadsV3:
      obs.prob, obs.x, obs.y = 1., [gap + 1.52] * 6, [0.] * 6
      obs.v, obs.a = [v_lead] * 6, [-3.] * 6
    model.action.desiredAcceleration = accel
    if end is not None:
      # The range and speed of the lead are wrong in these frames as well.
      model.position.x = [end * t / model.position.t[-1] for t in model.position.t]
      model.velocity.x = [end / model.position.t[-1]] * len(model.position.t)
      for obs in model.leadsV3:
        obs.x, obs.v = [33.] * 6, [-4.] * 6
    planner.update(sm)
    return planner.output_a_target if planner.camera_input_valid else None

  for _ in range(30):
    target = frame()
  assert target < -.5
  return planner, sm, frame, target


def test_brakes_stay_on_through_the_recorded_glitch(braking):
  _, _, frame, target = braking
  for end in (-90., -237., -255., -316., -162., -147., -31., .9, -4., -1.4, -.1):
    new = frame(end)
    assert new is not None and new <= target + 1e-6 or end > 0 and new is not None
    target = new
  assert frame() < -.5


def test_never_accelerates_on_an_unusable_prediction(braking):
  _, _, frame, _ = braking
  for i in range(20):
    assert frame(-50., gap=80., v_lead=20., accel=1.5) <= 0., i


def test_lasting_fault_hands_over_once_and_recovers(braking):
  planner, _, frame, _ = braking
  results = [frame(-50., gap=80., v_lead=20., accel=0.) for _ in range(120)]
  assert all(r is not None for r in results[:40])
  assert all(r is None for r in results[42:])  # no repeated on and off
  assert frame() is not None and planner.motion_usable


def test_measured_lead_keeps_braking_longer_than_the_limit(braking):
  planner, _, frame, _ = braking
  if planner.vision_only:
    pytest.skip('no measured lead')
  results = [frame(-50., gap=7., v_lead=1., accel=0.) for _ in range(60)]
  assert all(r is not None and r < -.5 for r in results)


@pytest.mark.parametrize('case', ['nan', 'disengaged', 'stock', 'radar'])
def test_other_faults_are_still_rejected_at_once(braking, case):
  planner, sm, frame, _ = braking
  if case == 'disengaged':
    sm['selfdriveState'].enabled = False
  elif case == 'stock':
    planner.CP.openpilotLongitudinalControl = False
  elif case == 'radar':
    if planner.vision_only:
      pytest.skip('does not use radar')
    sm['radarState'].radarErrors.canError = True
  assert frame(math.nan if case == 'nan' else -50.) is None
