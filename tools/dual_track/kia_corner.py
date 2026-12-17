"""Causal, offline-only Kia turn preview. No CAN, Params writes, or actuator outputs."""
from collections import deque
from dataclasses import dataclass
import math
from statistics import median

from opendbc.car.hyundai.phase1 import KIA_TURN_PLATFORMS
from openpilot.selfdrive.controls.lib.hkg_phase1 import (CURVE_APPROACH_DECEL, CURVE_DELAY, CURVE_HORIZON,
                                                       CURVE_LAT_ACCEL, MIN_CURVE_SPEED, curve_speed_target)
from openpilot.selfdrive.modeld.constants import ModelConstants

# Research thresholds in SI units. A tracking deficit is not a measured EPS limit.
MAX_EXTRA_TIME = .35
EXTRA_DECEL = .45
PREPARE_TIME = 1.  # Spread small remaining speed differences across at least one second.
MIN_CURVE = .003
MAX_SPEED = 60 / 3.6
PREVIEW_N = sum(t <= CURVE_HORIZON for t in ModelConstants.T_IDXS)
# The two high-minimum-speed platforms only participate above their own
# minSteerSpeed. Never recommend crossing that threshold to enter a bend.
PLATFORMS = KIA_TURN_PLATFORMS | {'KIA_NIRO_PHEV', 'KIA_OPTIMA_G4'}


@dataclass(frozen=True)
class Preview:
  reason: str
  fixed: float | None = None        # instantaneous speed envelopes, m/s
  adaptive: float | None = None
  entry_in: float | None = None    # time to prepare for the projected bend, s
  earlier: float = 0.
  deficit: float = 0.
  longitudinal: bool = False       # recorded authority only, never a command
  prepare_speed: float | None = None  # qualified speed preview after existing deceleration
  apex_speed: float | None = None  # supported bend speed, independent of wheel shortfall


def approaching(model, speed, side):
  """Locate a tightening bend using three contiguous signed predictions."""
  yaw, vx = model.orientationRate.z, model.velocity.x
  x, y, z = model.position.x, model.position.y, model.position.z
  # curve_speed_target has already checked shape, finiteness, speed and jumps.
  signed = [side * yaw[i] / vx[i] for i in range(PREVIEW_N)]
  distances = [0.]
  for i in range(1, PREVIEW_N):
    step = math.hypot(x[i] - x[i-1], y[i] - y[i-1], z[i] - z[i-1])
    if step <= 0. or x[i] < x[i-1]:
      return None
    distances.append(distances[-1] + step)
  if min(signed) < -MIN_CURVE:
    return None
  points = [(distances[i], median(signed[i-1:i+2])) for i in range(1, PREVIEW_N - 1)
            if distances[i] <= speed * CURVE_HORIZON and min(signed[i-1:i+2]) >= MIN_CURVE]
  if not points:
    return None
  peak = max(k for _, k in points)
  if peak < max(.008, signed[0] * 1.10):
    return None
  # Use the first approach to the broad peak instead of a noisy single argmax.
  return next(point for point in points if point[1] >= .85 * peak), points


class KiaCorner:
  """One vehicle/segment at a time. Only learn within the current bend."""
  def __init__(self):
    self.history = deque(maxlen=10)
    self.key = None
    self.last = None
    self.weight = 0.
    self.below_count = 0
    self.approach_speed = None

  def reset(self, reason):
    self.history.clear()
    self.key = self.last = None
    self.weight = 0.
    self.below_count = 0
    self.approach_speed = None
    return Preview(reason)

  def update(self, now, cp, cs, cc, output, controls, model, enabled, *, fresh):
    if (cp.brand != 'hyundai' or cp.carFingerprint not in PLATFORMS or cp.notCar or cp.dashcamOnly
        or cp.steerControlType not in ('angle', 'torque')):
      return self.reset('unsupported')
    v = cs.vEgo
    target, actual = controls.desiredCurvature, controls.curvature
    wanted, wheel = cc.actuators.steeringAngleDeg, cs.steeringAngleDeg
    angle = cp.steerControlType == 'angle'
    command = output.steeringAngleDeg if angle else output.torque
    if not all(math.isfinite(x) for x in (now, v, cs.aEgo, target, actual, wanted, wheel, command, cp.minSteerSpeed,
                                          model.action.desiredCurvature, output.torqueOutputCan)):
      return self.reset('invalid')
    if (not fresh or not cs.canValid or cs.canTimeout or cs.steerFaultTemporary or cs.steerFaultPermanent
        or cs.gearShifter != 'drive' or cs.standstill or not cc.latActive):
      return self.reset('unavailable')
    if cs.steeringPressed or cs.brakePressed or model.meta.laneChangeState != 'off':
      return self.reset('override')
    if not (1. < cp.wheelbase < 6. and 4. < cp.steerRatio < 40.):
      return self.reset('geometry')
    if not max(MIN_CURVE_SPEED, cp.minSteerSpeed) <= v < MAX_SPEED:
      return self.reset('speed')
    side = 1 if target > 0 else -1
    if (not MIN_CURVE <= abs(target) <= .2 or not 0. < side * actual <= .2
        or side * model.action.desiredCurvature <= 0 or side * wanted >= 0 or side * wheel >= 0
        or side * command >= 0 or (angle and output.torqueOutputCan <= 0)
        or model.meta.desire == ('turnLeft' if side > 0 else 'turnRight')
        or (cs.leftBlinker if side > 0 else cs.rightBlinker)):
      return self.reset('inconsistent')
    fixed = curve_speed_target(model, v)
    if fixed is None or not math.isfinite(fixed):
      return self.reset('invalid_preview')
    bend = approaching(model, v, side)
    if bend is None:
      return self.reset('no_approach')
    (distance, entry_curve), points = bend
    # Manual longitudinal and stock ACC traces can only supply separate diagnostics.
    longitudinal = bool(enabled and cp.openpilotLongitudinalControl and cc.longActive and not cs.gasPressed)
    key = (cp.carFingerprint, cp.flags, angle, side, model.actionModelId, str(model.actionModelSource),
           longitudinal, cs.gasPressed)
    frame = model.frameId
    if self.last is not None:
      prev_time, prev_frame, prev_target = self.last
      if frame <= prev_frame or now <= prev_time:
        return self.reset('old_frame')
      if self.key != key or frame != prev_frame + 1 or not .02 <= now - prev_time <= .10:
        self.reset('discontinuity')
      elif abs(target) < prev_target * .95:
        return self.reset('unwinding')
    self.key, self.last = key, (now, frame, abs(target))

    # Require both an angular shortfall and curvature shortfall. They share the
    # same steering sensor. Do not treat them as independent measurements.
    shortfall = min(1. - abs(actual / target), (abs(wanted) - abs(wheel)) / max(abs(wanted), 10.))
    self.history.append((now, abs(wanted), abs(wheel), max(0., shortfall)))
    if len(self.history) < 5 or now - self.history[0][0] < .18:
      return Preview('qualifying', fixed, fixed, longitudinal=longitudinal)
    deficit = median(row[3] for row in self.history)
    # Estimate time to catch up from two short groups rather than a noisy
    # one-tick derivative. A shrinking demand or a reversing wheel invalidates it.
    first, last = list(self.history)[:3], list(self.history)[-3:]
    dt = last[1][0] - first[1][0]
    rate = (median(r[2] for r in last) - median(r[2] for r in first)) / dt
    if rate < -2. or last[1][1] < first[1][1] - 1.:
      return self.reset('unwinding')
    gap = max(0., median(r[1] - r[2] for r in last) - 1.)
    # Bounded scheduling margin, not a fitted actuator delay. Avoid extrapolating
    # a stopped wheel. Cap the time by both the relative and absolute shortfall.
    catch_up = gap / max(rate, 5.)
    demand = min(1., max(0., (deficit - .08) / .32), catch_up / MAX_EXTRA_TIME)
    elapsed = now - self.history[-2][0]
    self.weight += max(-2. * elapsed, min(4. * elapsed, demand - self.weight))
    margin = MAX_EXTRA_TIME * self.weight
    accel = CURVE_LAT_ACCEL * (1. - .25 * self.weight)
    baseline_time = max(0., distance / v - CURVE_DELAY)
    earlier = min(baseline_time, margin)
    ceiling = fixed
    if self.weight > 0.:
      for d, curvature in points:
        entry_sq = max(MIN_CURVE_SPEED**2, accel / curvature)
        remaining = max(0., d - v * (CURVE_DELAY + margin))
        ceiling = min(ceiling, math.sqrt(entry_sq + 2. * CURVE_APPROACH_DECEL * remaining))
      # A mild but tightening bend can stay below the lateral acceleration
      # budget while the wheel is still falling behind. Compare the kinematic
      # wheel angle at entry with the observed slew over this turn only.
      if (now - self.history[0][0] >= .3 and rate >= 5. and distance / v >= .65
          and deficit > .08 and gap > 1. and entry_curve > abs(target)):
        entry_angle = math.degrees(math.atan(cp.wheelbase * entry_curve)) * cp.steerRatio
        required = (entry_angle - abs(wheel)) / rate
        if required > distance / v:
          # Constant-deceleration estimate: distance = (v + v_entry) * time / 2.
          # Limit the incremental estimate to 10% and the approach budget.
          reduction = min(.10 * v * self.weight, CURVE_APPROACH_DECEL * distance / v,
                          2. * (v - distance / required))
          ceiling = min(ceiling, max(MIN_CURVE_SPEED, v - reduction))
    # Advance preparation for the existing comfort speed, but never turn a
    # tracking error alone into additional braking on an otherwise mild bend.
    # Use the same signed, three-point-supported curvature as the preview.
    apex_speed = max(MIN_CURVE_SPEED, math.sqrt(CURVE_LAT_ACCEL / max(k for _, k in points)))
    ceiling = min(fixed, max(ceiling, apex_speed))
    if ceiling < cp.minSteerSpeed:
      return self.reset('below_steer_speed')
    # Do not double-count a slowdown already under way. Extrapolate at most
    # one second and require three successive frames of residual shortfall.
    expected = v + min(0., cs.aEgo) * min(1., distance / v)
    if longitudinal and self.weight > 0. and shortfall > 0. and ceiling < expected - .2:
      self.below_count += 1
    else:
      self.below_count = 0
      self.approach_speed = None
    if self.below_count >= 3:
      previous = v if self.approach_speed is None else self.approach_speed
      decel = min(EXTRA_DECEL, max(0., previous - ceiling) / PREPARE_TIME)
      self.approach_speed = min(v, max(ceiling, previous - decel * elapsed))
    return Preview('tracking' if not self.weight else 'margin', fixed, ceiling, baseline_time - earlier,
                   earlier, deficit, longitudinal, self.approach_speed, apex_speed)
