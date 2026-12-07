from types import SimpleNamespace as NS

import pytest
from openpilot.cereal import car, log
from openpilot.selfdrive.controls.lib.near_radar import ClosingLead, guard_plan, turn_blocked


class Messages(dict):
  def all_checks(self, services):
    return True


@pytest.mark.parametrize(('corner_clear','occupied','driver','expected'), [
  (False, False, True, True), (None, False, True, True), (True, True, False, True),
  (True, None, False, True), (True, None, True, False), (True, False, False, False),
])
def test_pending_assisted_turn_admission(corner_clear, occupied, driver, expected):
  assert turn_blocked(corner_clear, occupied, driver) is expected


@pytest.mark.parametrize('camera_only', [True, False])
@pytest.mark.parametrize('enabled', [True, False])
def test_release_planner_applies_opt_in_radar_veto_after_planning(monkeypatch, camera_only, enabled):
  from openpilot.common.driving_planner import SUNNY_RELEASE, SUNNY_RELEASE_VISION
  from openpilot.selfdrive.controls.lib import near_radar, upstream_planner
  from openpilot.selfdrive.controls.lib.sunny_cruise_planner import make_longitudinal_planner

  monkeypatch.setattr(upstream_planner, 'Params', lambda: NS(get_bool=lambda k: enabled and k == 'LowSpeedRadarGuard'))
  monkeypatch.setattr(upstream_planner, 'LongitudinalMpc', lambda **kwargs: NS(solve_time=0.))
  cp = car.CarParams.new_message(drivingPlannerMode=SUNNY_RELEASE_VISION if camera_only else SUNNY_RELEASE,
                                 openpilotLongitudinalControl=True)
  planner = make_longitudinal_planner(cp)
  sm = Messages(carState=car.CarState.new_message(canValid=True, vEgo=3., gearShifter='drive'),
                radarState=log.RadarState.new_message(), selfdriveState=NS(enabled=True), carControl=NS(longActive=True))
  planner.leads = log.RadarState.new_message() if camera_only else sm['radarState']
  lead = sm['radarState'].leadOne
  lead.status, lead.radar, lead.radarTrackId, lead.dRel, lead.vRel = True, True, 4, 2.5, -2.
  planner.plan_source, planner.speed_reason = 'cruise', 'cruise'
  planner.camera_input_valid = planner.ceiling_available = True
  planner.cruise_target, planner.t_follow, planner.output_a_target = 30., 1.5, .5
  sent = {}
  monkeypatch.setattr(near_radar, 'boot_time_ns', lambda: sm.logMonoTime['modelV2'])
  for i in range(3):
    stamp = 10**9 + 50_000_000*i
    sm.logMonoTime = dict.fromkeys([*sm, 'modelV2'], stamp)
    radar = sm['radarState']
    radar.mdMonoTime = radar.carStateMonoTime = radar.liveTracksMonoTime = stamp
    planner.publish(sm, NS(send=sent.__setitem__))
  plan = sent['longitudinalPlan'].longitudinalPlan
  assert sent['longitudinalPlan'].valid
  assert (plan.speedConstraint == 'nearRadar') is enabled
  assert plan.allowThrottle is not enabled and plan.aTarget == (0. if enabled else .5)
  if camera_only:
    assert not plan.hasLead and not plan.cameraLeadState.leadOne.status


@pytest.mark.parametrize('a', [.5, -1.5])
def test_confirmed_radar_veto_preserves_braking_and_yields_to_driver(a):
  sm = Messages(carState=car.CarState.new_message(canValid=True, vEgo=3., gearShifter='drive'),
                radarState=log.RadarState.new_message(), selfdriveState=NS(enabled=True), carControl=NS(longActive=True))
  lead = sm['radarState'].leadOne
  lead.status, lead.radar, lead.radarTrackId, lead.dRel, lead.vRel = True, True, 4, 2.5, -2.
  guard = ClosingLead()
  def tick(i, *, pedal=False, stale=False, enabled=True):
    now = 10**9 + i*50_000_000
    sm.logMonoTime = dict.fromkeys(sm, now)
    rs = sm['radarState']
    rs.mdMonoTime = rs.carStateMonoTime = now
    rs.liveTracksMonoTime = now - (300_000_000 if stale else 0)
    sm['carState'].gasPressed = pedal
    plan = log.LongitudinalPlan.new_message(allowThrottle=True, aTarget=a, vTargetNow=4., jTargetNow=.5, speedConstraint='cruise')
    guard_plan(guard, plan, sm, now, enabled)
    return plan
  assert tick(0).allowThrottle and tick(1).allowThrottle
  p = tick(2)
  assert not p.allowThrottle and p.aTarget == min(a, 0.) and p.vTargetNow == 3 and p.jTargetNow == 0
  assert p.speedConstraint == ('nearRadar' if a > 0 else 'cruise')
  assert tick(3, pedal=True).allowThrottle and tick(4).allowThrottle
  assert tick(5, stale=True).allowThrottle and tick(6, enabled=False).allowThrottle
