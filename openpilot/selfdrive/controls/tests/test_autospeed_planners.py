from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.cereal import car, log
from openpilot.common.driving_planner import selected_sunny_mode
from openpilot.selfdrive.controls.lib import upstream_planner
from openpilot.selfdrive.controls.lib.sunny_cruise_planner import make_longitudinal_planner
from openpilot.selfdrive.controls.tests.test_sunny_cruise_planner import advance
from openpilot.selfdrive.controls.tests.test_sunny_planner import highway_inputs


@pytest.fixture(params=[0, 1, 2, None], ids=['default', 'radar-cruise', 'camera-cruise', 'legacy-vision'])
def driving(request, monkeypatch):
  monkeypatch.setattr(upstream_planner, 'Params', lambda: NS(get_bool=lambda _: False))
  cp = car.CarParams.new_message()
  cp.openpilotLongitudinalControl = True
  cp.wheelbase, cp.steerRatio, cp.vEgoStopping, cp.longitudinalActuatorDelay = 2.9, 16., .3, .5
  cp.drivingPlannerMode = selected_sunny_mode(cp, request.param)
  planner = (upstream_planner.LongitudinalPlanner(cp, init_v=25., vision_only=True) if request.param is None else
             make_longitudinal_planner(cp, init_v=25.))
  sm = highway_inputs()
  sm['carControl'] = NS(orientationNED=[0., 0., 0.])
  sm['carState'].vCruise = 120.
  sm['selfdriveState'].experimentalMode = bool(request.param)
  sm['selfdriveState'].personality.raw = log.LongitudinalPersonality.standard
  model = sm['modelV2']
  model.action.desiredAcceleration = .2
  for lead in model.init('leadsV3', 2):
    lead.prob = 0.
    lead.x, lead.y, lead.v, lead.a = [120.], [0.], [25.], [0.]

  def fixed_mpc(leads, personality, **kwargs):
    # Hold the MPC candidate constant so the source of the published target is observable.
    mpc = planner.mpc
    mpc.source = upstream_planner.LongitudinalPlanSource.cruise
    mpc.v_solution = 25. + upstream_planner.T_IDXS_MPC
    mpc.a_solution = np.ones_like(upstream_planner.T_IDXS_MPC)
    mpc.j_solution = np.zeros_like(upstream_planner.T_IDXS_MPC[:-1])
  monkeypatch.setattr(planner.mpc, 'update', fixed_mpc)

  def frame():
    advance(sm)
    model.position.x = [27. * t for t in model.position.t]
    planner.update(sm)
    sent = {}
    planner.publish(sm, NS(send=sent.__setitem__))
    return sent['longitudinalPlan']

  return planner, sm, frame


def test_factory_blended_publishes_scene_and_driver_ceiling(driving):
  planner, sm, frame = driving
  for _ in range(140):
    msg = frame()
  assert msg.valid and msg.longitudinalPlan.longitudinalMode == ('' if planner.vision_only and not planner.sunny else 'blended')
  assert msg.longitudinalPlan.longitudinalPlanSource == 'e2e'
  assert msg.longitudinalPlan.aTarget == pytest.approx(.37, abs=.001)
  # A lower speed set by the driver still wins with a clear, accelerating model.
  sm['carState'].vCruise = 70.
  for _ in range(80):
    msg = frame()
  assert msg.longitudinalPlan.aTarget <= -.49 and msg.longitudinalPlan.longitudinalPlanSource == 'cruise'
  assert planner.accel_boost.bias.x == 0.
  # Stop and braking remain effective on the very first frame even with another candidate active.
  sm['modelV2'].action.desiredAcceleration, sm['modelV2'].action.shouldStop = -1., True
  msg = frame()
  assert msg.longitudinalPlan.shouldStop and msg.longitudinalPlan.aTarget <= -1.


@pytest.mark.parametrize('event', ['gas', 'brake', 'stock', 'CAN', 'lead', 'forceDecel'])
def test_scene_boost_clears_on_driver_or_control_veto(driving, event):
  planner, sm, frame = driving
  for _ in range(40):
    frame()
  assert planner.accel_boost.bias.x > 0.
  if event == 'gas':
    sm['carState'].gasPressed = True
  elif event == 'brake':
    sm['carState'].brakePressed = True
  elif event == 'stock':
    planner.CP.openpilotLongitudinalControl = False
  elif event == 'CAN':
    sm['carState'].canTimeout = True
  elif event == 'lead':
    lead = sm['radarState'].leadOne
    lead.status, lead.radar, lead.dRel, lead.vLead, lead.vLeadK = True, True, 80., 27., 27.
    lead.radarTrackId, lead.vRel, lead.aLeadTau = 4, 2., 1.5
    obs = sm['modelV2'].leadsV3[0]
    obs.prob, obs.x, obs.v = .95, [81.52], [27.]
  else:
    sm['controlsState'].forceDecel = True
  frame()
  assert planner.accel_boost.bias.x == 0.


def test_experimental_off_respects_explicit_cruise_planner(driving):
  planner, sm, frame = driving
  sm['selfdriveState'].experimentalMode = False
  for _ in range(120):
    msg = frame()
  mode = msg.longitudinalPlan.longitudinalMode
  if not planner.sunny:
    assert mode == '' and planner.accel_boost.bias.x > 0.
  elif planner.planner_profile == 'sunny':
    assert mode == 'blended' and planner.accel_boost.bias.x > 0.
  else:
    assert mode == 'acc' and planner.accel_boost.bias.x == 0.
