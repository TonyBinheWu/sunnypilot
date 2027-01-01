"""Cruise and lead MPC from sunnypilot release-mici (3d22676469, MIT).

Copyright (c) 2021-, rav4kumar, Haibin Wen, sunnypilot and contributors.
"""
import math

import numpy as np
from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX

from openpilot.cereal import log
from openpilot.common.constants import CV
from openpilot.common.driving_planner import FORMOSA_10, SUNNY_RELEASE, SUNNY_RELEASE_VISION
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET
from openpilot.selfdrive.controls.lib.autospeed import get_cruise_accel
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.lib.smart_curves import small_model
from openpilot.selfdrive.controls.lib.sunny_longitudinal import DynamicExperimentalControl, acc_comfort_limit, dec_coast_limit
from openpilot.selfdrive.controls.lib.upstream_mpc.long_mpc import STOP_DISTANCE, LongitudinalPlanSource, get_T_FOLLOW
from openpilot.selfdrive.controls.lib.upstream_planner import (
  CONTROL_N_T_IDX, T_IDXS_MPC, LongitudinalPlanner, assisted_ceiling, camera_leads, get_accel_from_plan, model_throttle_limit,
)


def make_longitudinal_planner(CP, init_v=0.):
  if CP.drivingPlannerMode == FORMOSA_10:
    from openpilot.selfdrive.controls.lib.formosa10 import FormosaPlanner
    return FormosaPlanner(CP, init_v=init_v)
  if CP.drivingPlannerMode in (SUNNY_RELEASE, SUNNY_RELEASE_VISION):
    return SunnyCruisePlanner(CP, init_v=init_v, vision_only=CP.drivingPlannerMode == SUNNY_RELEASE_VISION)
  return LongitudinalPlanner(CP, init_v=init_v, sunny=True)


STOP_POSITION_TOLERANCE = .25  # metres across the entire predicted path
MAX_STOPPING_SPEED = .5  # m/s, upper bound even for cars with a higher stopping threshold


def near_stop_prediction(cs, model, stopping_speed):
  """A bounded, slightly negative prediction can request braking as the vehicle settles in Drive."""
  x = model.position.x
  if not (len(x) and x[-1] < 0. and model.action.shouldStop and str(cs.gearShifter) == 'drive'):
    return False
  # The brake pedal and OEM Auto Hold can both be off while openpilot holds the car.
  near_stop = abs(cs.vEgo) <= .1 if cs.standstill else 0. <= cs.vEgo <= min(stopping_speed, MAX_STOPPING_SPEED)
  speed_limit = .2 if cs.standstill else MAX_STOPPING_SPEED
  return (near_stop and all(abs(v) <= STOP_POSITION_TOLERANCE for v in x)
          and all(abs(v) <= speed_limit for v in model.velocity.x))


def valid_observations(model, *, near_stop=False, min_endpoint=None):
  if min_endpoint is None:
    min_endpoint = -STOP_POSITION_TOLERANCE if near_stop else 0.
  if len(model.leadsV3) < 2 or not DynamicExperimentalControl.valid_trajectory(model, min_endpoint=min_endpoint):
    return False
  for i in range(2):
    obs = model.leadsV3[i]
    if not (0. <= obs.prob <= 1. and all(len(v) and math.isfinite(v[0]) for v in (obs.x, obs.y, obs.v, obs.a))):
      return False
  return all(np.isfinite(series).all() for series in (model.position.x, model.position.t, model.velocity.x, model.orientationRate.z))


BRAKE_HOLD_TIME = 1.        # s an existing brake request is kept after the prediction becomes unusable
UNUSABLE_MOTION_TIME = 2.   # s before the plan is given up, unless a lead still requires braking


def backward_prediction(model):
  """A complete, finite model output whose only defect is driving backwards.

  Sudden braking ahead can produce this for a few frames. It is no reason to release the brakes."""
  return valid_observations(model, min_endpoint=-math.inf)


def valid_fused_leads(radar, stamp):
  errors = radar.radarErrors
  if not (0 < radar.mdMonoTime and 0 <= stamp - radar.mdMonoTime <= 150_000_000):
    return False
  if errors.canError or errors.radarFault or errors.wrongConfig or errors.radarUnavailableTemporary:
    return False
  return all(not lead.status or all(map(math.isfinite, (lead.dRel, lead.vLead, lead.aLeadK, lead.aLeadTau, lead.modelProb)))
             for lead in (radar.leadOne, radar.leadTwo))


class SunnyCruisePlanner(LongitudinalPlanner):
  def __init__(self, CP, init_v=0., init_a=0., dt=DT_MDL, *, vision_only=False, formosa10=False):
    super().__init__(CP, init_v, init_a, dt, sunny=True, vision_only=vision_only, formosa10=formosa10)
    self.planner_profile = 'sunnyVision' if vision_only else 'sunnyRelease'
    self.lead_filters = [FirstOrderFilter(0., .2, dt) for _ in range(2)]
    self.a_desired = init_a
    self.prev_upper = ACCEL_MAX
    self.last_eof = 0
    self.camera_input_valid = False
    self.unusable_since = None  # model time at which the predicted motion became unusable
    self.motion_usable = True

  def invalidate(self):
    self.unusable_since = None
    if self.camera_input_valid:
      self.mpc.reset()
    self.camera_input_valid = False
    self.dec = None
    self.longitudinal_mode = ''
    self.allow_throttle = False
    self.curve_speed.reset()
    self.accel_boost.reset()
    for filt in self.lead_filters:
      filt.x = 0.

  def accept_inputs(self, sm, upper, near_stop):
    cs, model = sm['carState'], sm['modelV2']
    stamp, eof = sm.logMonoTime['modelV2'], model.timestampEof
    v_ego = cs.vEgo
    gas = model.meta.disengagePredictions.gasPressProbs
    if not (0 < eof <= stamp and stamp - eof <= 250_000_000
            and all(abs(stamp - sm.logMonoTime[k]) <= 150_000_000 for k in ('carState', 'controlsState'))):
      self.invalidate()
      return False
    usable = valid_observations(model, near_stop=near_stop)
    continuous = ((not self.previous_model_stamp or 0 < stamp - self.previous_model_stamp <= 150_000_000)
                  and eof > self.last_eof)
    self.previous_model_stamp, self.last_eof = max(stamp, self.previous_model_stamp), max(eof, self.last_eof)
    if not (continuous
            and sm.all_checks(['modelV2', 'carState', 'controlsState', 'selfdriveState', 'liveParameters'])
            and cs.canValid and not cs.canTimeout and upper is not None
            # Only a plan that is already running continues. After giving up, a usable prediction has to return.
            and (usable or self.camera_input_valid and backward_prediction(model))
            and all(map(math.isfinite, (v_ego, cs.aEgo, sm['liveParameters'].roll, model.action.desiredAcceleration,
                                        model.action.desiredCurvature))) and len(gas) > 1 and 0. <= gas[1] <= 1.):
      self.invalidate()
      return False
    if self.vision_only:
      self.leads = camera_leads(model, v_ego, self.lead_filters)
    else:
      if not sm.all_checks(['radarState']) or not valid_fused_leads(sm['radarState'], stamp):
        self.invalidate()
        return False
      self.leads = sm['radarState']

    self.motion_usable = usable
    if usable:
      self.unusable_since = None
    elif self.unusable_since is None:
      self.unusable_since = stamp
    self.camera_input_valid = True
    self.ceiling_available = math.isfinite(cs.vCruise) and 0. < cs.vCruise < V_CRUISE_UNSET
    self.cruise_target = min(cs.vCruise, V_CRUISE_MAX) if self.ceiling_available else 0.
    return True

  def update(self, sm):
    cs, model = sm['carState'], sm['modelV2']
    sd, controls = sm['selfdriveState'], sm['controlsState']
    v_ego = cs.vEgo
    gas = model.meta.disengagePredictions.gasPressProbs
    steer_angle = cs.steeringAngleDeg - sm['liveParameters'].angleOffsetDeg
    upper = acc_comfort_limit(self.CP, v_ego, steer_angle)
    was_valid, previous_target = self.camera_input_valid, self.output_a_target
    near_stop = near_stop_prediction(cs, model, self.CP.vEgoStopping)
    if not self.accept_inputs(sm, upper, near_stop):
      return
    if self.ceiling_available:
      v_cruise, ceiling_reason = assisted_ceiling(sm, self.cruise_target * CV.KPH_TO_MS, self.map_curve and small_model(sm), self.speed_limit)
    else:
      v_cruise, ceiling_reason = v_ego, 'cruiseUnset'
    if controls.forceDecel:
      v_cruise, ceiling_reason = 0., 'forceDecel'
    active = self.CP.openpilotLongitudinalControl and sd.enabled and controls.longControlState != LongCtrlState.off
    reset = not active or not self.ceiling_available
    if reset or not was_valid:
      self.v_desired_filter.x = v_ego
      self.a_desired = float(np.clip(cs.aEgo, ACCEL_MIN, upper))
      self.prev_upper = upper
      self.curve_speed.reset()
      self.a_cruise = self.a_desired
      self.accel_boost.reset()
    self.v_desired_filter.x = max(0., self.v_desired_filter.update(v_ego))

    self.allow_throttle, upper = model_throttle_limit(sm, v_ego, gas[1], upper)

    if self.dec is None:
      self.dec = DynamicExperimentalControl(not self.vision_only and not self.CP.radarUnavailable)
    urgency = self.dec.slowdown_urgency(v_ego, 0. if near_stop else model.position.x[-1])
    mode = self.dec.update(cs, urgency, self.leads.leadOne, self.mpc.crash_cnt)
    dec_active = self.dec_enabled and sd.experimentalMode
    blended = sd.experimentalMode and (not dec_active or mode == 'blended')
    level = personality = sd.personality.raw
    if personality == log.LongitudinalPersonality.moreRelaxed:
      personality = log.LongitudinalPersonality.relaxed
    self.t_follow = self.style.follow(level, get_T_FOLLOW(personality, cruise_obstacle=True))
    self.mpc.set_weights(not (reset or cs.standstill), personality)
    self.mpc.set_cur_state(self.v_desired_filter.x, self.a_desired)
    self.mpc.update(self.leads, personality=personality, v_cruise=v_cruise, t_follow=self.t_follow)
    if self.mpc.solution_status or not all(np.isfinite(s).all() for s in (self.mpc.v_solution, self.mpc.a_solution, self.mpc.j_solution)):
      self.invalidate()
      return

    self.v_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.v_solution)
    self.a_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.a_solution)
    self.j_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC[:-1], self.mpc.j_solution)
    previous_a = self.a_desired
    self.a_desired = float(np.interp(self.dt, CONTROL_N_T_IDX, self.a_desired_trajectory))
    self.v_desired_filter.x += self.dt * (previous_a + self.a_desired) / 2.
    target = get_accel_from_plan(self.v_desired_trajectory, self.a_desired_trajectory, CONTROL_N_T_IDX,
                                 self.CP.longitudinalActuatorDelay + DT_MDL)
    self.plan_source = self.mpc.source
    self.output_should_stop = self.v_desired_trajectory[0] < self.CP.vEgoStopping and target < .1
    self.fcw = self.mpc.crash_cnt > 2 and not cs.standstill
    # Preserve explicit stop intent, imminent braking and the fork's optional vision curve assist even during a mode transition.
    cut_in = not self.vision_only and self.leads.leadCutInRisk.status
    if model.action.shouldStop or self.mpc.crash_cnt or cut_in or model.action.desiredAcceleration <= -1.:
      blended = True
    curve = self.curve_speed.update(model, sm['liveParameters'].roll,
                                    enabled=not reset and not (cs.gasPressed or cs.brakePressed) and (blended or self.vision_curve))
    if curve < 0.:
      blended = True
    model_accel = model.action.desiredAcceleration + curve
    boost_allowed = (active and not reset and blended and self.allow_throttle and curve == 0. and v_ego < v_cruise
                     and not (cs.standstill or cs.cruiseState.standstill or cs.softHoldActive or cs.brakePressed or cs.gasPressed
                              or controls.forceDecel or self.output_should_stop or self.mpc.crash_cnt or cut_in
                              or self.leads.leadOne.status or self.leads.leadTwo.status))
    model_accel = self.accel_boost.update(model, v_ego, personality, model_accel, eligible=boost_allowed)
    if blended:
      self.output_should_stop |= model.action.shouldStop
      if model_accel < target:
        target, self.plan_source = model_accel, LongitudinalPlanSource.e2e
    if active and not reset and blended:
      self.a_cruise = get_cruise_accel(v_cruise, v_ego, self.a_cruise, self.output_a_target, self.dt,
                                       force_decel=controls.forceDecel)
      self.output_should_stop |= v_ego < .3 and self.a_cruise < .1
      if self.a_cruise < target:
        target, self.plan_source = self.a_cruise, LongitudinalPlanSource.cruise
    else:
      self.a_cruise = float(np.clip(cs.aEgo, ACCEL_MIN, ACCEL_MAX))
    curve_request = self.curve_request(sm, active and not reset)
    if curve_request is not None and curve_request[0] < target:
      target, self.plan_source = curve_request[0], LongitudinalPlanSource.cruise
      ceiling_reason = curve_request[1]
    self.longitudinal_mode = ('decBlended' if blended else 'decAcc') if dec_active else 'blended' if blended else 'acc'
    if not active:
      self.longitudinal_mode = ''
    self.speed_reason = {LongitudinalPlanSource.cruise: ceiling_reason, LongitudinalPlanSource.e2e: 'e2eCurve' if curve < 0. else 'e2e',
                         LongitudinalPlanSource.lead0: 'visionLead' if self.vision_only else 'lead0',
                         LongitudinalPlanSource.lead1: 'visionLead' if self.vision_only else 'lead1'}[self.plan_source]
    if dec_active and active and not reset:
      self.prev_upper = dec_coast_limit(self.prev_upper, upper, self.allow_throttle)
    else:
      self.prev_upper = float(np.clip(upper, self.prev_upper - .05, self.prev_upper + .05))
    if target > self.prev_upper:
      self.speed_reason = 'accComfort' if self.allow_throttle else 'modelCoast'
    self.output_a_target = float(np.clip(target, ACCEL_MIN, self.prev_upper))
    if not self.keep_braking(sm, previous_target, was_valid):
      return
    self.guard_target(cs, controls, active, near_stop, cut_in, v_cruise, ceiling_reason)

  def keep_braking(self, sm, previous, was_valid):
    """Without a usable predicted motion: never accelerate, never release the brakes, follow the leads.

    False when the plan has to be given up, which asks the driver to take over like any invalid input."""
    if self.motion_usable:
      return True
    active = self.CP.openpilotLongitudinalControl and sm['selfdriveState'].enabled and self.ceiling_available
    elapsed = (sm.logMonoTime['modelV2'] - self.unusable_since) * 1e-9
    leads = self.plan_source in (LongitudinalPlanSource.lead0, LongitudinalPlanSource.lead1)
    lead_braking = leads and not self.vision_only and self.output_a_target < -.5
    if not active or elapsed > UNUSABLE_MOTION_TIME and not lead_braking:
      self.invalidate()
      return False
    limit = previous if was_valid and elapsed <= BRAKE_HOLD_TIME else 0.
    self.allow_throttle = False
    self.output_a_target = min(self.output_a_target, limit, 0.)
    return True

  def guard_target(self, cs, controls, active, near_stop, cut_in, v_cruise, ceiling_reason):
    v_ego = cs.vEgo
    if near_stop:
      self.allow_throttle = False
      self.output_should_stop = True
      self.output_a_target = min(0., self.output_a_target)
      self.speed_reason = 'stopPlan'
    if self.output_a_target > 0.:
      # The MPC rate cost can retain positive acceleration for the first few frames of a sudden cut-in.
      closing = any(lead.status and lead.vLead < v_ego - .5 and lead.dRel <= STOP_DISTANCE + self.t_follow * v_ego
                    for lead in (self.leads.leadOne, self.leads.leadTwo))
      for limited, reason in ((not active, 'inactive'), (cs.brakePressed or cs.gasPressed, 'driverOverride'),
                              (cs.softHoldActive, 'softHold'), (controls.forceDecel, 'forceDecel'),
                              (self.output_should_stop, 'stopPlan'), (self.fcw, 'collisionWarning'), (cut_in, 'cutIn'),
                              (closing, 'closingLead'), (not self.ceiling_available, 'cruiseUnset'), (v_ego >= v_cruise, ceiling_reason)):
        if limited:
          self.output_a_target, self.speed_reason = 0., reason
          break
