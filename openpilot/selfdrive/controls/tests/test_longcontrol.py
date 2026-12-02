from functools import partial

import pytest

from openpilot.cereal import car, log
from openpilot.selfdrive.controls.lib.longcontrol import LongControl, LongCtrlState, long_control_state_trans
from openpilot.selfdrive.controls.tests.test_longcontrol_hyundai_tuning import make_cp


# Supply the current controller inputs for these no-lead state transitions.
transition = partial(long_control_state_trans, a_ego=0.0, stopping_accel=-0.5, radarState=log.RadarState.new_message())


@pytest.mark.parametrize("brand", ["hyundai", "toyota", "gm"])
def test_model_stop_holds_measured_deceleration_and_keeps_stronger_demands(brand):
  cp = make_cp(brand)
  cp.stopAccel = -2.
  control = LongControl(cp)
  control.long_control_state = LongCtrlState.pid
  control.last_output_accel = -.81
  cs = car.CarState.new_message(canValid=True, gearShifter="drive", vEgo=.9, aEgo=-.8)
  plan = log.LongitudinalPlan.new_message(modelMonoTime=1_000_000_000, aTarget=-.79, shouldStop=True)
  radar = log.RadarState.new_message()
  def tick(enabled=True):
    return control.update(True, cs, plan, (-3.5, 2.), 0., radar, model_stop=enabled)[0]
  for _ in range(25):
    assert tick() == pytest.approx(-.81)
  assert tick(False) < -.81
  cs.aEgo = 0.  # No measured response: restore the vehicle stopping ramp.
  previous = control.last_output_accel
  assert tick() < previous
  cs.aEgo, plan.aTarget = -1., -2.5
  assert tick() <= -2.5
  cs.standstill, cs.vEgo, cs.aEgo = True, 0., 0.
  control.last_output_accel, plan.aTarget = -.8, 0.
  assert tick() < -.8


def test_model_stop_release_uses_consecutive_fresh_plans_only_at_standstill():
  cp = make_cp()
  cp.stopAccel = -2.
  control = LongControl(cp)
  control.long_control_state = LongCtrlState.stopping
  cs = car.CarState.new_message(canValid=True, gearShifter="drive", standstill=True)
  plan = log.LongitudinalPlan.new_message(aTarget=.3)
  radar = log.RadarState.new_message()
  def tick(ms, stop=False):
    plan.modelMonoTime = ms * 1_000_000
    plan.shouldStop = stop
    control.update(True, cs, plan, (-3.5, 2.), 0., radar, model_stop=True)
    return control.long_control_state
  for ms, stop in ((1000, False), (1000, False), (1050, True), (1100, False), (1150, False), (1200, True),
                   (1250, False), (1500, False), (1550, False), (1600, False)):
    assert tick(ms, stop) == LongCtrlState.stopping
  assert tick(1650) == LongCtrlState.pid
  assert tick(1700, True) == LongCtrlState.stopping
  cs.standstill, cs.vEgo = False, 1.
  assert tick(1750) == LongCtrlState.pid


@pytest.mark.parametrize("field", ["stockAeb", "stockFcw", "fcw"])
def test_model_standstill_does_not_release_through_a_collision_alert(field):
  control = LongControl(make_cp())
  control.long_control_state = LongCtrlState.stopping
  cs = car.CarState.new_message(canValid=True, gearShifter="drive", standstill=True)
  plan = log.LongitudinalPlan.new_message(aTarget=.2)
  setattr(plan if field == "fcw" else cs, field, True)
  radar = log.RadarState.new_message()
  for frame in range(6):
    plan.modelMonoTime = 1_000_000_000 + frame * 50_000_000
    control.update(True, cs, plan, (-3.5, 2.), 0., radar, model_stop=True)
    assert control.long_control_state == LongCtrlState.stopping


@pytest.mark.parametrize("condition", ["above_approach", "stale", "can_timeout", "driver_brake", "fallback", "cut_in", "close_lead"])
def test_model_approach_uses_vehicle_ramp_outside_comfort_conditions(condition):
  cp = make_cp()
  cp.stopAccel = -2.
  cs = car.CarState.new_message(canValid=True, gearShifter="drive", vEgo=.8, aEgo=-.9)
  cs.canTimeout, cs.brakePressed = condition == "can_timeout", condition == "driver_brake"
  if condition == "above_approach":
    cs.vEgo = 2.
  plan = log.LongitudinalPlan.new_message(modelMonoTime=1_000_000_000, aTarget=-.8, shouldStop=True)
  radar = log.RadarState.new_message()
  radar.leadCutInRisk.status = condition == "cut_in"
  radar.leadOne.status, radar.leadOne.dRel = condition == "close_lead", .5
  results = []
  for enabled in (False, condition != "fallback"):
    control = LongControl(cp)
    control.long_control_state, control.last_output_accel = LongCtrlState.stopping, plan.aTarget
    results.append(control.update(True, cs, plan, (-3.5, 2.), .3 if condition == "stale" else 0., radar, model_stop=enabled)[0])
  assert results[0] == results[1] < -.8


class TestLongControlStateTransition:

  def test_stay_stopped(self):
    CP = car.CarParams.new_message()
    active = True
    current_state = LongCtrlState.stopping
    next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=True, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.stopping
    next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=False, brake_pressed=True, cruise_standstill=False)
    assert next_state == LongCtrlState.stopping
    next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=False, brake_pressed=False, cruise_standstill=True)
    assert next_state == LongCtrlState.stopping
    next_state = transition(CP, active, current_state, v_ego=1.0,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.pid
    active = False
    next_state = transition(CP, active, current_state, v_ego=1.0,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
    assert next_state == LongCtrlState.off

def test_engage():
  CP = car.CarParams.new_message()
  active = True
  current_state = LongCtrlState.off
  next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=True, brake_pressed=False, cruise_standstill=False)
  assert next_state == LongCtrlState.stopping
  next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=False, brake_pressed=True, cruise_standstill=False)
  assert next_state == LongCtrlState.stopping
  next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=False, brake_pressed=False, cruise_standstill=True)
  assert next_state == LongCtrlState.stopping
  next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
  assert next_state == LongCtrlState.pid

def test_starting():
  CP = car.CarParams.new_message(startingState=True, vEgoStarting=0.5)
  active = True
  current_state = LongCtrlState.starting
  next_state = transition(CP, active, current_state, v_ego=0.1,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
  assert next_state == LongCtrlState.starting
  next_state = transition(CP, active, current_state, v_ego=1.0,
                             should_stop=False, brake_pressed=False, cruise_standstill=False)
  assert next_state == LongCtrlState.pid
