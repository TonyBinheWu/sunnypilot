"""FormosaPilot 1.0. Autospeed adapted from commaai/openpilot v1.0, 8773a6b3 (MIT).

The fork retains input validity checks, pedal overrides and closing lead guards.
"""
import math

import numpy as np
from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX

from openpilot.cereal import log
from openpilot.common.constants import ACCELERATION_DUE_TO_GRAVITY, CV
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.controls.lib import upstream_planner
from openpilot.selfdrive.controls.lib.autospeed import get_cruise_accel
from openpilot.selfdrive.controls.lib.camera_limit import CameraLimit
from openpilot.selfdrive.controls.lib.highway_hold import HighwayHold
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.lib.sunny_cruise_planner import SunnyCruisePlanner, near_stop_prediction
from openpilot.selfdrive.controls.lib.upstream_mpc.long_mpc import LongitudinalPlanSource, get_T_FOLLOW
from openpilot.selfdrive.controls.lib.upstream_planner import (
  CONTROL_N_T_IDX, T_IDXS_MPC, get_accel_from_plan, model_throttle_limit, should_stop,
)
from openpilot.selfdrive.modeld.constants import ModelConstants

PLAN_GATE = [-0.5, 1.0]
MAX_LAT_ACCEL = 2.8
MAX_ACCEL_OFFSET = 0.5
MAX_OFFSET_JERK = 0.5
LOOKAHEAD_TIME = 6.0


class CurveSpeed:
  def __init__(self, dt):
    self.dt = dt
    self.accel_offset = 0.0

  def reset(self):
    self.accel_offset = 0.0

  def update(self, model, roll):
    target = 0.0
    for t, v, yaw_rate in zip(model.position.t, model.velocity.x, model.orientationRate.z, strict=False):
      # lat_accel = v * yaw_rate - ACCELERATION_DUE_TO_GRAVITY * (roll + predicted_roll)
      lat_accel = v * yaw_rate - ACCELERATION_DUE_TO_GRAVITY * roll
      if t < LOOKAHEAD_TIME and abs(lat_accel) >= MAX_LAT_ACCEL:
        target = -MAX_ACCEL_OFFSET
        break
    max_step = MAX_OFFSET_JERK * self.dt
    self.accel_offset = float(np.clip(target, self.accel_offset - max_step, self.accel_offset + max_step))
    return self.accel_offset


def get_accel_boost(personality=log.LongitudinalPersonality.standard):
  # extra accel on top of the model's in m/s^2, and the extra fraction of the model's accel when speeding up
  if personality == log.LongitudinalPersonality.relaxed:
    return 0.0, 0.0
  elif personality == log.LongitudinalPersonality.standard:
    return 0.15, 0.1
  elif personality == log.LongitudinalPersonality.aggressive:
    return 0.3, 0.2
  else:
    raise NotImplementedError("Longitudinal personality not supported")


class AccelBoost:
  def __init__(self, dt=DT_MDL):
    self.plan_ahead_filter = FirstOrderFilter(0.0, 0.3, dt, initialized=False)  # smooths 1-3 frame blips in the plan
    self.bias_filter = FirstOrderFilter(0.0, 1.0, dt)  # the bias drops at once when the plan slows and comes back over ~1 s

  def reset(self):
    self.plan_ahead_filter.initialized = False
    self.bias_filter.x = 0.0

  def update(self, sm, output_a_target_e2e, curve_offset, personality):
    bias, gain = get_accel_boost(personality)
    pos = sm['modelV2'].position
    # m/s the plan's average speed over the next 10 s (distance / time) runs ahead of the current speed
    plan_ahead = pos.x[-1] / pos.t[-1] - max(sm['carState'].vEgo, 1.0) if len(pos.x) else PLAN_GATE[0]
    self.plan_ahead_filter.update(plan_ahead)
    gate = np.interp(self.plan_ahead_filter.x, PLAN_GATE, [0.0, 1.0]) if curve_offset == 0.0 else 0.0  # clear road ahead, none while slowing for a curve
    self.bias_filter.x = min(self.bias_filter.x, bias * gate)  # drop at once when a slowdown shows up in the plan
    self.bias_filter.update(bias * gate)  # come back slowly once it clears

    gas_boost = gate * gain * max(output_a_target_e2e, 0.0)  # boost gas only while the road ahead is clear, braking is left to the model
    return output_a_target_e2e + gas_boost + self.bias_filter.x


class FormosaPlanner(SunnyCruisePlanner):
  def __init__(self, CP, init_v=0., init_a=0., dt=DT_MDL):
    super().__init__(CP, init_v, init_a, dt, formosa10=True)
    self.planner_profile = 'formosa10'
    self.dec_enabled = False
    settings = upstream_planner.Params()
    self.signs = CameraLimit() if settings.get_bool('FormosaCameraLimit') and settings.get_bool('IsMetric') else None
    self.camera_limit = 0
    self.curve_speed = CurveSpeed(dt)
    self.accel_boost = AccelBoost(dt)
    self.highway = HighwayHold(dt)
    self.model_step = 0.

  def update(self, sm):
    cs, model = sm['carState'], sm['modelV2']
    sd, controls = sm['selfdriveState'], sm['controlsState']
    near_stop = near_stop_prediction(cs, model, self.CP.vEgoStopping)
    was_valid, previous_target = self.camera_input_valid, self.output_a_target
    if not self.accept_inputs(sm, ACCEL_MAX, near_stop):
      return
    if (model.position.t[-1] <= 0. or any(len(lead.a) != len(ModelConstants.LEAD_T_IDXS) or not np.isfinite(lead.a).all()
                                          for lead in (model.leadsV3[0], model.leadsV3[1]))):
      self.invalidate()
      return

    active = self.CP.openpilotLongitudinalControl and sd.enabled and controls.longControlState != LongCtrlState.off
    reset = not active or not was_valid or not self.ceiling_available
    v_ego = cs.vEgo
    v_cruise = self.cruise_target * CV.KPH_TO_MS if self.ceiling_available else v_ego
    ceiling_reason = 'cruise' if self.ceiling_available else 'cruiseUnset'
    if self.signs is not None:
      self.camera_limit = self.signs.update(sm, self.cruise_target, active and self.ceiling_available)
      if self.camera_limit and self.ceiling_available:
        self.cruise_target = min(self.cruise_target, self.camera_limit)
        v_cruise, ceiling_reason = self.cruise_target * CV.KPH_TO_MS, 'speedLimit'
    if controls.forceDecel:
      v_cruise, ceiling_reason = 0., 'forceDecel'
    if reset:
      self.v_desired_filter.x = v_ego
      self.output_a_target = self.a_cruise = float(np.clip(cs.aEgo, ACCEL_MIN, ACCEL_MAX))
      self.accel_boost.reset()
      self.curve_speed.reset()
    self.v_desired_filter.x = max(0., self.v_desired_filter.update(v_ego))

    level = personality = sd.personality.raw
    if personality == log.LongitudinalPersonality.moreRelaxed:
      personality = log.LongitudinalPersonality.relaxed
    self.t_follow = self.style.follow(level, get_T_FOLLOW(personality))
    self.mpc.set_weights(not (reset or cs.standstill), personality)
    self.mpc.set_cur_state(self.v_desired_filter.x, self.output_a_target)
    self.mpc.update(self.leads, personality=personality, model=model if self.motion_usable else None, t_follow=self.t_follow)
    if self.mpc.solution_status or not all(np.isfinite(s).all() for s in (self.mpc.v_solution, self.mpc.a_solution, self.mpc.j_solution)):
      self.invalidate()
      return

    self.v_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.v_solution)
    self.a_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.a_solution)
    self.j_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC[:-1], self.mpc.j_solution)
    self.fcw = self.mpc.crash_cnt > 2 and not cs.standstill
    previous = self.output_a_target
    follow = get_accel_from_plan(self.v_desired_trajectory, self.a_desired_trajectory, CONTROL_N_T_IDX,
                                 self.CP.longitudinalActuatorDelay + DT_MDL)
    curve = self.curve_speed.update(model, sm['liveParameters'].roll)
    model_accel = self.accel_boost.update(sm, model.action.desiredAcceleration + curve, curve, personality)
    hold = self.highway.update(sm, self.leads, curve, self.t_follow, v_cruise, active and not reset and self.motion_usable and not controls.forceDecel)
    # The wish is met gently and given up at once
    self.model_step = 0. if hold is None else min(max(0., hold - model_accel), self.model_step + .3 * self.dt)
    model_accel += self.model_step
    self.a_cruise = get_cruise_accel(v_cruise, self.v_desired_filter.x, self.a_cruise, previous, self.dt,
                                     force_decel=controls.forceDecel)
    candidates = [(follow, self.mpc.source, should_stop(v_ego, follow)),
                  (self.a_cruise, LongitudinalPlanSource.cruise, should_stop(v_ego, self.a_cruise)),
                  (model_accel, LongitudinalPlanSource.e2e, model.action.shouldStop)]
    curve_request = self.curve_request(sm, active and not reset)
    if curve_request is not None and curve_request[0] < self.a_cruise:
      candidates.append((curve_request[0], LongitudinalPlanSource.cruise, False))
      if ceiling_reason != 'forceDecel':
        ceiling_reason = curve_request[1]
    if not all(math.isfinite(a) for a, _, _ in candidates):
      self.invalidate()
      return
    target, self.plan_source, _ = min(candidates, key=lambda c: c[0])
    self.output_should_stop = any(stop for _, _, stop in candidates)
    self.longitudinal_mode = 'autospeed' if active else ''
    self.speed_reason = {LongitudinalPlanSource.cruise: ceiling_reason, LongitudinalPlanSource.e2e: 'e2eCurve' if curve < 0. else 'cruiseRamp' if self.model_step > 0. else 'e2e',
                         LongitudinalPlanSource.lead0: 'lead0', LongitudinalPlanSource.lead1: 'lead1'}[self.plan_source]
    gas = model.meta.disengagePredictions.gasPressProbs[1]
    self.allow_throttle, upper = model_throttle_limit(sm, v_ego, gas, ACCEL_MAX)
    if target > upper and not self.allow_throttle:
      self.speed_reason = 'modelCoast'
    self.output_a_target = float(np.clip(target, ACCEL_MIN, upper))
    if not self.keep_braking(sm, previous_target, was_valid):
      return
    self.guard_target(cs, controls, active, near_stop, self.leads.leadCutInRisk.status, v_cruise, ceiling_reason)
    self.v_desired_filter.x += self.dt * (self.output_a_target + previous) / 2.
