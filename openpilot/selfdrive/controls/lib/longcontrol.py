import math
import numpy as np
from openpilot.cereal import car
from openpilot.common.realtime import DT_CTRL
from openpilot.selfdrive.controls.lib.drive_helpers import CONTROL_N
from openpilot.common.pid import PIDController
from openpilot.selfdrive.modeld.constants import ModelConstants
from opendbc.car.hyundai.values import HyundaiFlags, is_ray_pedal_control
from openpilot.selfdrive.controls.lib.cruise_coasting import (
  CruiseCoastingControl, MAX_PLAN_AGE, coasting_relief, no_coasting_lead,
)

CONTROL_N_T_IDX = ModelConstants.T_IDXS[:CONTROL_N]
STOP_APPROACH_TIME = 1.25  # seconds to stop at the current deceleration
EASE_SPEED = 3.0  # m/s, below it the brakes ease off with the plan
EASE_RATE = 2.0  # m/s^3
EASE_GAP = 2.0  # m that stay to the vehicle ahead
START_CONFIRM_NS = 150_000_000
MAX_PLAN_GAP_NS = 100_000_000

HYUNDAI_LONGITUDINAL_KP = 1.0
HYUNDAI_LONGITUDINAL_KI = 0.0
HYUNDAI_LONGITUDINAL_KF = 1.0

LongCtrlState = car.CarControl.Actuators.LongControlState


def long_control_state_trans(CP, active, long_control_state, v_ego,
                             should_stop, brake_pressed, cruise_standstill, a_ego, stopping_accel, radarState):
  stopping_condition = should_stop
  starting_condition = (not should_stop and
                        not cruise_standstill and
                        not brake_pressed)
  started_condition = v_ego > CP.vEgoStarting

  if not active:
    long_control_state = LongCtrlState.off

  else:
    if long_control_state == LongCtrlState.off:
      if not starting_condition:
        long_control_state = LongCtrlState.stopping
      else:
        if starting_condition and CP.startingState:
          long_control_state = LongCtrlState.starting
        else:
          long_control_state = LongCtrlState.pid

    elif long_control_state == LongCtrlState.stopping:
      if starting_condition and CP.startingState:
        long_control_state = LongCtrlState.starting
      elif starting_condition:
        long_control_state = LongCtrlState.pid

    elif long_control_state in [LongCtrlState.starting, LongCtrlState.pid]:
      if stopping_condition:
        long_control_state = LongCtrlState.stopping
      elif started_condition:
        long_control_state = LongCtrlState.pid
  return long_control_state

class LongControl:
  def __init__(self, CP):
    self.CP = CP
    self.long_control_state = LongCtrlState.off
    self.pid = PIDController((CP.longitudinalTuning.kpBP, CP.longitudinalTuning.kpV),
                             (CP.longitudinalTuning.kiBP, CP.longitudinalTuning.kiV),
                             k_f=CP.longitudinalTuning.kf, rate=1 / DT_CTRL)
    self.last_output_accel = 0.0
    self.first_go_plan_ns = self.last_go_plan_ns = 0
    self.coasting = CruiseCoastingControl()

    self.stopping_accel = CP.stopAccel
    self.j_lead = 0.0

    ray_pedal_control = is_ray_pedal_control(CP)
    self.hyundai_fixed_longitudinal_tuning = CP.brand == "hyundai" and not ray_pedal_control
    if self.hyundai_fixed_longitudinal_tuning:
      self._apply_hyundai_longitudinal_tuning()
    elif CP.brand == "toyota":
      self._apply_toyota_longitudinal_tuning()

    # These cars take over the last 0.7 m/s themselves, so nothing is needed from us to hold them
    self.eases_stop = CP.brand == "hyundai" and bool(CP.flags & HyundaiFlags.CANFD) and CP.openpilotLongitudinalControl

    self.use_accel_pid = False
    if CP.brand == "toyota":
      self.use_accel_pid = True

  def _apply_hyundai_longitudinal_tuning(self):
    # Hyundai, Kia, and Genesis all use the opendbc "hyundai" brand. Keep the
    # complete acceleration/deceleration feedforward path intact instead of
    # allowing a stale or unsafe persistent tuning value to override it.
    self.pid._k_p = ([0.0], [HYUNDAI_LONGITUDINAL_KP])
    self.pid._k_i = ([0.0], [HYUNDAI_LONGITUDINAL_KI])
    self.pid.k_f = HYUNDAI_LONGITUDINAL_KF

  def _apply_toyota_longitudinal_tuning(self):
    # Toyota's CarController closes the acceleration loop at the PCM send rate.
    # Pass the planner target through; a second acceleration PID here feeds
    # measured-acceleration noise and duplicate correction into that loop.
    self.pid._k_p = ([0.0], [0.0])
    self.pid._k_i = ([0.0], [0.0])
    self.pid.k_f = 1.0

  def reset(self):
    self.pid.reset()
    self.coasting.reset()

  def _stops_by_plan(self, CS, long_plan, t_since_plan, radarState):
    """The plan and the car both brake enough to stop soon and with room ahead, so the brakes may ease off with the plan."""
    target = long_plan.aTarget
    if not (self.eases_stop and long_plan.shouldStop and CS.canValid and not CS.canTimeout and CS.gearShifter == 'drive'
            and not (CS.brakePressed or CS.gasPressed or CS.softHoldActive > 0 or CS.standstill or CS.cruiseState.standstill)
            and not (long_plan.fcw or CS.stockAeb or CS.stockFcw or radarState.leadCutInRisk.status)
            and 0 <= t_since_plan <= MAX_PLAN_AGE and all(map(math.isfinite, (CS.vEgo, CS.aEgo, target)))
            and 0. < CS.vEgo <= EASE_SPEED and max(CS.aEgo, target) <= -CS.vEgo / STOP_APPROACH_TIME):
      return False
    room = EASE_GAP + CS.vEgo ** 2 / (-2. * max(CS.aEgo, target))
    return all(not lead.status or lead.dRel > room for lead in (radarState.leadOne, radarState.leadTwo))

  def update(self, active, CS, long_plan, accel_limits, t_since_plan, radarState, *, model_stop=False):
    """Update the longitudinal state machine and acceleration controller."""
    soft_hold_active = CS.softHoldActive > 0
    a_target_ff = long_plan.aTarget
    v_target_now = long_plan.vTargetNow
    j_target_now = long_plan.jTargetNow
    should_stop = long_plan.shouldStop
    model_stop = (model_stop and active and self.CP.openpilotLongitudinalControl and CS.canValid and not CS.canTimeout
                  and CS.gearShifter == 'drive' and not (CS.brakePressed or CS.gasPressed or soft_hold_active)
                  and 0 <= t_since_plan <= MAX_PLAN_AGE and long_plan.modelMonoTime > 0
                  and all(map(math.isfinite, (CS.vEgo, CS.aEgo, a_target_ff))))
    collision_alert = model_stop and (long_plan.fcw or CS.stockAeb or CS.stockFcw)
    stationary_hold = model_stop and self.long_control_state == LongCtrlState.stopping and CS.standstill and abs(CS.vEgo) <= .1
    if stationary_hold and collision_alert:
      should_stop = True
    # Only confirm a release from a stationary hold. A stop request takes effect
    # on its first frame. Re-reading one plan at 100 Hz cannot confirm a launch.
    if stationary_hold and not (should_stop or CS.cruiseState.standstill):
      stamp = long_plan.modelMonoTime
      if not self.first_go_plan_ns or not 0 <= stamp - self.last_go_plan_ns <= MAX_PLAN_GAP_NS:
        self.first_go_plan_ns = stamp
      self.last_go_plan_ns = stamp
      should_stop = stamp - self.first_go_plan_ns < START_CONFIRM_NS
    else:
      self.first_go_plan_ns = self.last_go_plan_ns = 0

    self.pid.neg_limit = accel_limits[0]
    self.pid.pos_limit = accel_limits[1]

    self.long_control_state = long_control_state_trans(self.CP, active, self.long_control_state, CS.vEgo,
                                                       should_stop, CS.brakePressed,
                                                       CS.cruiseState.standstill, CS.aEgo, self.stopping_accel, radarState)
    if active and soft_hold_active:
      self.long_control_state = LongCtrlState.stopping

    if self.long_control_state == LongCtrlState.off:
      self.reset()
      output_accel = 0.

    elif self.long_control_state == LongCtrlState.stopping:
      output_accel = self.last_output_accel

      if soft_hold_active:
        output_accel = self.CP.stopAccel
      approaching_stop = model_stop and should_stop and not CS.standstill and 0. < CS.vEgo <= 1.0
      if approaching_stop:
        output_accel = min(output_accel, a_target_ff)
      # Avoid adding the parked holding effort while both the vehicle and the
      # planner are already braking enough to complete a low-speed approach.
      tracking_stop = (approaching_stop and not (CS.cruiseState.standstill or collision_alert)
                       and not radarState.leadCutInRisk.status
                       and all(not lead.status or lead.dRel > CS.vEgo * STOP_APPROACH_TIME for lead in (radarState.leadOne, radarState.leadTwo))
                       and max(CS.aEgo, a_target_ff) <= -CS.vEgo / STOP_APPROACH_TIME)
      if self._stops_by_plan(CS, long_plan, t_since_plan, radarState):
        output_accel = min(a_target_ff, output_accel + EASE_RATE * DT_CTRL)
      elif not tracking_stop and output_accel > self.stopping_accel:
        output_accel = min(output_accel, 0.0)
        output_accel -= self.CP.stoppingDecelRate * DT_CTRL
      self.reset()

    elif self.long_control_state == LongCtrlState.starting:
      output_accel = self.CP.startAccel
      self.reset()

    else:  # LongCtrlState.pid
      target = getattr(long_plan, 'cruiseCoastingTarget', 0.0)
      percent = getattr(long_plan, 'cruiseCoastingPercent', 0)
      relief = 0.0
      if (target > 0.0 and percent > 0 and self.CP.openpilotLongitudinalControl and
          0.0 <= t_since_plan <= MAX_PLAN_AGE and
          long_plan.longitudinalPlanSource == 'cruise' and not long_plan.fcw and not should_stop and
          not CS.brakePressed and not CS.gasPressed and not CS.carrotCruise and
          abs(long_plan.cruiseTarget - CS.vCruise) < 0.001 and
          not CS.cruiseState.standstill and no_coasting_lead(radarState) and
          math.isfinite(CS.aEgo) and math.isfinite(a_target_ff) and math.isfinite(v_target_now) and
          accel_limits[1] >= 0.0):
        relief = coasting_relief(CS.vEgo, target, percent)
      if relief == 0.0:
        self.coasting.reset()
      if self.use_accel_pid:
        error = a_target_ff - CS.aEgo
      else:
        error = v_target_now - CS.vEgo
      previous_integral = self.pid.i
      output_accel = self.pid.update(error, speed=CS.vEgo, feedforward=a_target_ff)
      if relief > 0.0 and output_accel < 0.0:
        # Preserve the ordinary PID exactly for positive commands and at 0%.
        # Do not integrate a speed error whose braking output we are suppressing.
        self.pid.i = previous_integral
        output_accel = self.pid.update(error, speed=CS.vEgo, feedforward=a_target_ff, freeze_integrator=True)
        output_accel = self.coasting.apply(output_accel, relief, DT_CTRL)
      else:
        self.coasting.reset()

    self.last_output_accel = np.clip(output_accel, accel_limits[0], accel_limits[1])
    return self.last_output_accel, a_target_ff, j_target_now
