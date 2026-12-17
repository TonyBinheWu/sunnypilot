"""Distance-matched offline sensitivity study. No vehicle interface or control publisher."""
import argparse
from dataclasses import asdict, dataclass
import json
import math
from types import SimpleNamespace as NS

import numpy as np

from openpilot.selfdrive.controls.lib.hkg_phase1 import CURVE_RELEASE_ACCEL, CurveSpeedEnvelope
from openpilot.selfdrive.modeld.constants import ModelConstants
from .kia_corner import EXTRA_DECEL, KiaCorner
from .kia_corner_replay import events, samples

DT = .05
TIMES = np.asarray(ModelConstants.T_IDXS)
MODES = ('fixed', 'speed', 'timing', 'raw', 'entry_only', 'combined')


@dataclass(frozen=True)
class Response:
  # Hypothetical wheel response. These are not identified EPS properties.
  lag: float
  slew: float


RESPONSES = (Response(.15, 90.), Response(.35, 55.), Response(.65, 30.))


@dataclass
class Course:
  name: str
  cp: object
  distance: np.ndarray
  demand: np.ndarray
  speed: np.ndarray
  automatic: bool
  # Each recorded forecast stays associated with its original road position.
  forecasts: list | None = None


def recorded(path, start, stop):
  """Extract a single uninterrupted input trace. Do not bridge driver interventions."""
  if not math.isfinite(start) or not math.isfinite(stop) or stop <= start:
    raise ValueError('invalid time interval')
  rows = []
  forecasts = []
  for t, fresh, (cs, cc, ct, _, sd, cp, md) in samples(events(path)):
    if not start <= t < stop:
      continue
    active = sd.enabled and cc.longActive and cp.openpilotLongitudinalControl and not cs.gasPressed
    if (not fresh or not cc.latActive or cs.brakePressed or cs.steeringPressed or not cs.canValid or cs.canTimeout
        or cs.steerFaultTemporary or cs.steerFaultPermanent or cs.gearShifter != 'drive' or md.meta.laneChangeState != 'off'
        or cp.notCar or cp.dashcamOnly or not math.isfinite(cs.vEgo) or cs.vEgo <= 0 or not math.isfinite(ct.desiredCurvature)
        or (rows and (not .02 <= t - rows[-1][0] <= .1 or rows[-1][3] != active or md.frameId != rows[-1][4] + 1))):
      raise ValueError('select a continuous, healthy, single-authority interval')
    rows.append((t, cs.vEgo, ct.desiredCurvature, active, md.frameId))
    forecasts.append(md)
    vehicle = cp
  if len(rows) < 20 or rows[0][0] > start + .1 or rows[-1][0] < stop - .1:
    raise ValueError('incomplete interval')
  t, speed, demand = np.asarray(rows, dtype=float).T[:3]
  distance = np.r_[0., np.cumsum(np.diff(t) * (speed[1:] + speed[:-1]) / 2)]
  return Course(str(vehicle.carFingerprint), vehicle, distance, demand, speed, bool(rows[0][3]), forecasts)


def synthetic(kind, side=1, *, angle=False, stock=False):
  """Ramps, constant curvature, return to straight. No recorded sensor data."""
  cp = NS(brand='hyundai', carFingerprint='KIA_EV9' if angle else 'KIA_EV6', flags=0, notCar=False, dashcamOnly=False,
          steerControlType='angle' if angle else 'torque', steerRatio=16., wheelbase=3.1 if angle else 2.9,
          minSteerSpeed=0., openpilotLongitudinalControl=not stock)
  speed, peak = {'straight': (10., 0.), 'gentle': (12., .006), 'tight': (8., .055),
                 'medium': (11., .021), 'reverse': (9., .034), 'highway': (25., .002)}[kind]
  distance = np.arange(0., 100.1, .25)
  other = -peak if kind == 'reverse' else 0.
  k = np.interp(distance, [0., 15., 34., 43., 60., 72., 85., 100.], [0., 0., peak, peak, other, other, 0., 0.])
  return Course(kind, cp, distance, side * k, np.full_like(k, speed), not stock)


def stress_cases(seed=617):
  """Supplement the development courses with reproducible, independent shapes."""
  rng = np.random.default_rng(seed)
  for i in range(48):
    c = synthetic('medium', angle=bool(i % 2), stock=i % 4 == 3)
    c.name = f'sweep-{i:02d}'
    c.speed[:] = rng.uniform(6., 15.)
    peak = rng.uniform(.009, min(.065, 4. / c.speed[0]**2)) * rng.choice([-1., 1.])
    apex = rng.uniform(24., 40.)
    plateau = rng.uniform(1., 14.)
    end = apex + plateau + rng.uniform(12., 28.)
    c.demand[:] = np.interp(c.distance, [0., 12., apex, apex + plateau, end, 100.], [0., 0., peak, peak, 0., 0.])
    yield c, Response(float(rng.uniform(.12, .8)), float(rng.uniform(26., 100.)))


def forecast(course, position, speed, frame, demand):
  if course.forecasts is not None:
    return course.forecasts[frame]
  arc = speed * TIMES
  k = np.interp(position + arc, course.distance, course.demand)
  ds = np.diff(arc, prepend=0.)
  heading = np.cumsum(k * ds)
  axis = NS(x=np.cumsum(np.cos(heading) * ds), y=np.cumsum(np.sin(heading) * ds), z=np.zeros_like(arc))
  return NS(frameId=frame, actionModelSource='internal', actionModelId='synthetic', action=NS(desiredCurvature=demand),
            meta=NS(laneChangeState='off', desire='none'), position=axis, velocity=NS(x=np.full_like(arc, speed)),
            orientationRate=NS(z=k * speed))


def wheel_angle(cp, curvature):
  return -math.degrees(math.atan(cp.wheelbase * curvature)) * cp.steerRatio


def bound(x, limit):
  return min(limit, max(-limit, x))


def return_preview(model, desired, wheel, prior, previous, elapsed):
  """Offline trial of earlier unloading. Never add lock or cross center."""
  if (len(prior) < 3 or wheel * desired <= 0. or previous * desired > 0.
      or abs(wheel) <= abs(desired) + 1. or model.meta.laneChangeState != 'off'
      or not all(d * desired > 0. for d in prior)
      or not abs(prior[-3]) > abs(prior[-2]) > abs(prior[-1]) > abs(desired)):
    return 0.
  if len(model.velocity.x) != len(TIMES) or len(model.orientationRate.z) != len(TIMES):
    return 0.
  future = []
  for i in (0, 4, 6):
    v, yaw = model.velocity.x[i], model.orientationRate.z[i]
    if not (math.isfinite(v) and v >= 2. and math.isfinite(yaw) and yaw * desired < 0.):
      return 0.
    future.append(abs(yaw / v))
  if not future[0] > future[1] > future[2]:
    return 0.
  amount = min(5., .25 * (abs(wheel) - abs(desired)), .1 * abs(desired), abs(previous) + 15. * elapsed)
  return -math.copysign(amount, desired)


def simulate(course, response, mode):
  """Follow identical spatial demand with a first-order, slew-limited wheel."""
  if mode not in MODES or min(response.lag, response.slew) <= 0.:
    raise ValueError('invalid trial')
  use_speed, use_time = mode not in ('fixed', 'timing'), mode not in ('fixed', 'speed')
  cp = course.cp
  speed = cruise = float(course.speed[0])
  wheel = wheel_angle(cp, course.demand[0])
  position = accel = now = 0.
  reference = CurveSpeedEnvelope()
  candidate = KiaCorner()
  limit = None
  recovery_wait = 0.
  prior = []
  prepared_side, prepared_at = 0., -math.inf
  history = []
  for frame in range(5000):
    demand = float(np.interp(position, course.distance, course.demand))
    desired = wheel_angle(cp, demand)
    actual = -math.tan(math.radians(wheel / cp.steerRatio)) / cp.wheelbase
    model = forecast(course, position, speed, frame, demand)
    cs = NS(vEgo=speed, aEgo=accel, steeringAngleDeg=wheel, steeringPressed=False, gasPressed=not course.automatic,
            brakePressed=False, canValid=True, canTimeout=False, steerFaultTemporary=False, steerFaultPermanent=False,
            gearShifter='drive', standstill=False, leftBlinker=False, rightBlinker=False)
    cc = NS(latActive=True, longActive=course.automatic, actuators=NS(steeringAngleDeg=desired))
    # Direction/authority indicators for the preview only. No torque or bus model.
    output = NS(steeringAngleDeg=desired, torque=np.sign(desired), torqueOutputCan=1.)
    controls = NS(desiredCurvature=demand, curvature=actual)
    elapsed = now - history[-1][-1] if history else DT
    result = candidate.update(now, cp, cs, cc, output, controls, model, course.automatic, fresh=True)
    goal = reference.update(cs, model, cruise, enabled=True, fresh=True, active=course.automatic, dt=elapsed)
    reference_goal = goal
    if use_speed and result.prepare_speed is not None:
      goal = min(goal, result.prepare_speed)
    if use_speed and mode != 'raw' and course.automatic:
      # Slow the additional response only. A tighter fixed cap wins even
      # when it changes more rapidly than this experimental preference.
      previous_goal = history[-1][5] if history else cruise
      goal = min(reference_goal, max(goal, previous_goal - EXTRA_DECEL * elapsed))
      # Bound the transition back to the reference envelope after an extra
      # slowdown. Never raise a more restrictive reference speed.
      if limit is not None:
        # Catching up briefly does not mean the tightening bend has ended.
        # Hold only an existing reduction while the same bend still needs it.
        tightening = result.apex_speed is not None and result.apex_speed < limit
        lagging = abs(wheel - desired) > max(8., .15 * abs(desired))
        waiting = (tightening or lagging) and desired * wheel > 0. and recovery_wait < 2. and goal > limit
        if waiting:
          recovery_wait += elapsed
        goal = min(goal, limit if waiting else limit + CURVE_RELEASE_ACCEL * elapsed)
      limit = goal if goal < reference_goal else None
      if limit is None:
        recovery_wait = 0.
    # A hypothetical timing change uses only the available forecast. Do not
    # sample the future reference demand to select a better wheel angle.
    extra = 0.
    if use_time and result.earlier > 0.:
      yaw, vx = np.asarray(model.orientationRate.z), np.asarray(model.velocity.x)
      k = yaw / np.maximum(vx, 2.)
      delta = float(np.interp(result.earlier, TIMES, k) - k[0])
      if demand * delta > 0.:
        extra = wheel_angle(cp, demand + delta) - desired
        if mode != 'raw':
          # Taper the advance as the wheel catches up. Use observed states
          # only, never the simulated plant's hidden lag or slew limit.
          gap = max(0., abs(desired) - abs(wheel))
          previous = history[-1][4] if history else 0.
          extra = bound(extra, min(gap * .5, abs(previous) + 15. * elapsed, 5.))
    if use_time and mode != 'raw' and history and result.reason in ('tracking', 'margin', 'no_approach'):
      previous = history[-1][4]
      if previous * desired > 0. and abs(wheel) < abs(desired):
        extra = bound(previous + bound(extra - previous, 15. * elapsed), abs(desired) - abs(wheel))
    if extra * desired > 0.:
      prepared_side, prepared_at = math.copysign(1., desired), now
    if prepared_side * desired <= 0. or result.reason in ('old_frame', 'invalid', 'invalid_preview', 'override', 'unavailable', 'speed'):
      prepared_side = 0.
    if (mode == 'combined' and extra == 0. and history and prepared_side * desired > 0. and now - prepared_at < 4.
        and 5. <= speed < 60 / 3.6 and .02 <= elapsed <= .1):
      extra = return_preview(model, desired, wheel, prior, history[-1][4], elapsed)
    prior = prior[-2:] + [desired]
    history.append((position, wheel, speed, accel, extra, goal, now))
    if position >= course.distance[-1]:
      break
    # Each logged frame is consumed once at its measured path station. Speed
    # affects time to the next station, never which predictions are skipped.
    if course.forecasts is None:
      dt = DT
      position += speed * dt
    else:
      next_position = course.distance[frame + 1]
      dt = (next_position - position) / speed
      position = next_position
    now += dt
    step = (desired + extra - wheel) * (1. - math.exp(-dt / response.lag))
    wheel += bound(step, response.slew * dt)
    if course.automatic:
      # Identical illustrative speed response, including jerk and brake limits.
      accel += bound(bound((goal - speed) / .45, 1.2) - accel, 1.5 * dt)
      speed += accel * dt
    else:
      next_speed = float(np.interp(position, course.distance, course.speed))
      accel, speed = (next_speed - speed) / dt, next_speed
  else:
    raise ValueError('incomplete simulation')
  return np.array(history)


def metrics(course, history):
  # All trials use the same distance grid. Score the falling part separately.
  s, wheel, speed, accel, extra, goal, now = history.T
  dt = np.diff(now)
  x = np.arange(0., course.distance[-1], .25)
  target = np.interp(x, course.distance, course.demand)
  actual = np.interp(x, s, wheel)
  desired = -np.degrees(np.arctan(target * course.cp.wheelbase)) * course.cp.steerRatio
  error = actual - desired
  magnitude = abs(desired)
  slope = np.gradient(magnitude, x)
  # A momentary dip on the way in is not evidence of a return phase.
  apex = int(np.argmax(magnitude))
  has_return = magnitude[apex] > 1. and min(magnitude[apex:]) <= .5 * magnitude[apex]

  def rms(mask):
    return float(np.sqrt(np.mean(error[mask]**2))) if np.any(mask) else None

  return {
    'entry_rms_deg': rms(slope > .1), 'return_rms_deg': rms(slope < -.1) if has_return else None,
    'peak_error_deg': float(np.max(abs(error))), 'peak_extra_deg': float(np.max(abs(extra))),
    'peak_wheel_rate_dps': float(np.max(abs(np.diff(wheel)) / dt)),
    'min_kph': float(np.min(speed) * 3.6), 'peak_decel': float(max(0., -min(accel))) if course.automatic else None,
    'peak_jerk': float(np.max(abs(np.diff(accel)) / dt)) if course.automatic else None,
    'max_goal_jump_kph': float(max(0., max(np.diff(goal))) * 3.6),
    'max_extra_step_deg': float(max(abs(np.diff(extra)))),
    'goal_releases': int(np.sum(np.diff(goal) > .1)),
  }


def compare(course, responses=RESPONSES):
  return [{'response': asdict(r), **{mode: metrics(course, simulate(course, r, mode)) for mode in MODES}} for r in responses]


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  source = parser.add_mutually_exclusive_group()
  source.add_argument('--segment', nargs=3, metavar=('RLOG', 'START_MONO_S', 'STOP_MONO_S'))
  source.add_argument('--sweep', action='store_true')
  parser.add_argument('--seed', type=int, default=617)
  args = parser.parse_args()
  if args.sweep:
    trials = ((c, (r,)) for c, r in stress_cases(args.seed))
  elif args.segment:
    path, start, stop = args.segment
    trials = [(recorded(path, float(start), float(stop)), RESPONSES)]
  else:
    trials = [(synthetic(k), RESPONSES) for k in ('straight', 'gentle', 'medium', 'tight', 'reverse', 'highway')]
  for course, responses in trials:
    print(json.dumps({'offline': True, 'course': course.name, 'automatic': course.automatic,
                      'comparisons': compare(course, responses)}, allow_nan=False))


if __name__ == '__main__':
  main()
