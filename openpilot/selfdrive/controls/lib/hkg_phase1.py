"""Opt-in comfort targets, upstream of unchanged actuator and Panda guards.

These are software comfort choices, not learned or measured EPS capabilities.
No new steering authority, emergency maneuver or stock-ACC button transmission.
"""
import math
from statistics import median

from openpilot.selfdrive.modeld.constants import ModelConstants

CURVE_HORIZON = 4.0
CURVE_LAT_ACCEL = 2.0  # m/s^2 comfort target, not a hardware limit
CURVE_APPROACH_DECEL = 1.2  # m/s^2, speed-envelope construction only
CURVE_RELEASE_ACCEL = 0.5  # m/s^2, release of this ceiling only
CURVE_DELAY = 0.5  # s preview margin, not an identified actuator delay
MIN_CURVE_SPEED = 5.0  # m/s; this feature never requests a stop


def low_speed_response_tau(target, previous, speed, tau):
  """Reduce only existing same-direction turn-in lag; no target amplification.

  Return/reversal keeps the original filter. This also benefits angle variants
  without changing their steering protocol, angle ceiling or authority ramp.
  """
  if (not all(math.isfinite(v) for v in (target, previous, speed, tau)) or tau <= 0.
      or speed < .3 or target * previous < 0. or abs(target) <= abs(previous)):
    return tau
  weight = min(1., max(0., (40. - speed * 3.6) / 10.))
  return tau * (1. - .4 * weight)


class TurnInResponse:
  """Shorten only an existing model filter during a sustained, tightening turn."""
  def __init__(self):
    self.reset()

  def reset(self):
    self.frame = None
    self.stamp = 0.
    self.direction = self.count = 0
    self.source = self.model_id = None
    self.first_seen = 0.
    self.weight = 0.

  def update(self, model, cs, previous, tau, stamp, now):
    target = model.action.desiredCurvature
    speed = cs.vEgo * 3.6
    if (not 5. < speed < 30. or not 0. <= now - stamp < .1 or not 0.015 < abs(target) <= .2
        or not 0. < previous / target < 1. or cs.standstill or cs.brakePressed
        or model.actionModelId == 'lat2v' or model.meta.laneChangeState != 'off' or model.actionModelSource not in ('internal', 'usbGpu')):
      self.reset()
      return tau

    # Model coordinates are positive to the right. Intent alone cannot add curvature.
    direction = 1 if target > 0. else -1
    if (model.meta.desire != ('turnRight' if direction > 0 else 'turnLeft')
        or (cs.leftBlinker if direction > 0 else cs.rightBlinker)):
      self.reset()
      return tau

    frame = model.frameId
    if self.frame is not None and (direction != self.direction or model.actionModelSource != self.source
                                   or model.actionModelId != self.model_id
                                   or (frame == self.frame and stamp != self.stamp)
                                   or (frame != self.frame and (frame != self.frame + 1 or not .02 <= stamp - self.stamp < .1))):
      self.reset()
    if frame != self.frame:
      yaw, velocity = model.orientationRate.z, model.velocity.x
      # Predictions at 0.24, 0.48 and 0.79 s must agree on direction and bend.
      if len(yaw) != ModelConstants.IDX_N or len(velocity) != ModelConstants.IDX_N or not all(
          1. < velocity[i] <= 12. and .01 <= direction * yaw[i] / velocity[i] <= .2 for i in (5, 7, 9)):
        self.reset()
        return tau
      self.frame, self.stamp, self.direction = frame, stamp, direction
      self.source, self.model_id = str(model.actionModelSource), model.actionModelId
      self.first_seen = now
      self.count = min(5, self.count + 1)

    # Taper both speed edges and avoid a step when a third model frame qualifies.
    strength = min(1., (speed - 5.) / 5., (30. - speed) / 8., (abs(target) - .015) / .030)
    # Do not steepen the initial step when a 20 Hz target changes. Reduce the
    # lag over the following four control ticks, fading out on a late frame.
    ramp = max(0., min(1., (now - self.first_seen) / .04, (.08 - (now - stamp)) / .03))
    self.weight = strength * max(0, self.count - 2) / 3. * ramp
    return tau * (1. - .4 * self.weight)


class TurnPlan:
  """In a signaled turn the curvature of the model's own way a moment ahead, where that is tighter than what it asks for now.

  What the model asks for is the average of its way until the steering follows. In a turn at a junction that stayed near 0.054 1/m while its way
  went on with 0.063 to 0.073, and the driver had to help (EV6, 2027-01-01). Nothing is added beyond the model's way, and never while the driver steers.
  """
  AHEAD = 7, 9, 10                 # of T_IDXS: 0.48, 0.79 and 0.98 s
  SHARE, MOST = .3, .025           # of the way ahead, and 1/m
  RISE, FALL = .05, .15            # 1/m in a second
  CONFIRM = .15                    # s, three pictures

  def __init__(self):
    self.extra = self.seen = 0.

  def _wanted(self, model, cs):
    target, speed = model.action.desiredCurvature, cs.vEgo * 3.6
    if not math.isfinite(target) or not 5. < speed < 30. or cs.standstill or model.meta.laneChangeState != 'off':
      return 0.
    direction = {'turnRight': 1, 'turnLeft': -1}.get(str(model.meta.desire), 0)
    if not direction or (cs.leftBlinker if direction > 0 else cs.rightBlinker) or direction * target < .015:
      return 0.
    yaw, velocity = model.orientationRate.z, model.velocity.x
    if len(yaw) != ModelConstants.IDX_N or len(velocity) != ModelConstants.IDX_N:
      return 0.
    ahead = [direction * yaw[i] / max(velocity[i], 1.) for i in self.AHEAD]
    if not all(math.isfinite(k) and 0. < k <= .2 for k in ahead):
      return 0.
    way = median(ahead)
    return direction * max(0., min(way - direction * target, self.SHARE * way, self.MOST))

  def update(self, model, cs, dt, *, active, limited=False):
    """limited: the torque is still on its way, so nothing is added to what is asked for already."""
    wanted = self._wanted(model, cs) if active else 0.
    self.seen = self.seen + dt if wanted else 0.
    if self.seen < self.CONFIRM:
      wanted = 0.
    if not active or wanted * self.extra < 0.:
      self.extra = 0.
    if limited and abs(wanted) > abs(self.extra):
      wanted = self.extra
    step = (self.RISE if abs(wanted) > abs(self.extra) else self.FALL) * dt
    self.extra += max(-step, min(step, wanted - self.extra))
    return self.extra


def smooth_curvature(target, previous, speed, dt, base_tau=0.):
  """Extra bounded smoothing for small highway corrections, not low-speed turns.

  Large changes receive less filtering; no deadband or held steering target.
  Existing curvature accel/jerk clipping must still run after this function.
  """
  if not all(math.isfinite(v) for v in (target, previous, speed, dt, base_tau)) or dt <= 0:
    return target
  weight = min(1., max(0., (speed * 3.6 - 40.) / 40.))
  correction = abs(target - previous) * speed**2
  small = max(0., min(1., 1. - correction / .3))
  tau = max(0., base_tau) + weight * (.02 + .06 * small)
  # Integrate the extra time constant into the existing filter. Cascading two
  # steps that both use the final previous output multiplies their gains and
  # can turn a small comfort filter into nearly a second of steering lag.
  alpha = 1. - math.exp(-dt / tau) if tau > 0. else 1.
  return previous + (target - previous) * alpha


def curve_speed_target(model, speed):
  """Spatial preview: v_allowed^2 = a_lat/|k| + 2*a_decel*distance.

  Use only the near horizon, reject malformed geometry and remove isolated
  one-node curvature spikes. Repeated frames must not qualify a new curve.
  """
  arrays = (model.position.x, model.position.y, model.position.z, model.velocity.x, model.orientationRate.z)
  if any(len(a) != ModelConstants.IDX_N for a in arrays):
    return None
  n = sum(t <= CURVE_HORIZON for t in ModelConstants.T_IDXS)
  # DynamicListReader supports integer indexing, not Python slices.
  values = tuple(tuple(a[i] for i in range(n)) for a in arrays)
  if not all(math.isfinite(v) for a in values for v in a):
    return None
  x, y, z, velocity, yaw = values
  distances, curves = [0.], []
  for i in range(n):
    if velocity[i] < 2. or abs(yaw[i] / velocity[i]) > .2:
      return None
    curves.append(abs(yaw[i] / velocity[i]))
    if i:
      step = math.sqrt(sum((a[i] - a[i-1])**2 for a in (x, y, z)))
      duration = ModelConstants.T_IDXS[i] - ModelConstants.T_IDXS[i-1]
      if step > max(5., max(velocity[i], velocity[i-1], speed) * duration * 2.):
        return None
      distances.append(distances[-1] + step)
  if distances[-1] < 1.:
    return None
  ceiling = math.inf
  # Interior samples require neighboring evidence, including both ends of the
  # preview. A one-node spike at the horizon must not trigger braking either.
  for i in range(1, n-1):
    curve = median(curves[i-1:i+2])
    if curve <= 1e-5 or distances[i] > speed * CURVE_HORIZON:
      continue
    turn_speed_sq = max(MIN_CURVE_SPEED**2, CURVE_LAT_ACCEL / curve)
    distance = max(0., distances[i] - speed * CURVE_DELAY)
    ceiling = min(ceiling, math.sqrt(turn_speed_sq + 2. * CURVE_APPROACH_DECEL * distance))
  return ceiling


class CurveSpeedEnvelope:
  def __init__(self):
    self.reset()

  def reset(self):
    self.last_frame = None
    self.repeat_age = 0.
    self.confirmations = 0
    self.ceiling = None
    self.reason = 'inactive'

  def update(self, cs, model, cruise, *, enabled, fresh, active, dt):
    healthy = (cs.canValid and not cs.canTimeout and not cs.steerFaultTemporary and not cs.steerFaultPermanent
               and not cs.gasPressed and not cs.brakePressed and not cs.steeringPressed
               and cs.gearShifter == 'drive' and not cs.standstill)
    if (not enabled or not fresh or not active or not healthy
        or not all(math.isfinite(v) for v in (cs.vEgo, cruise, dt))
        or cs.vEgo < MIN_CURVE_SPEED or cruise <= 0. or not 0. < dt <= .1):
      self.reset()
      return cruise
    frame = int(model.frameId)
    if self.last_frame is not None and frame <= self.last_frame:
      if frame < self.last_frame:
        self.reset()
        return cruise
      self.repeat_age += dt
      if self.repeat_age > .2:
        self.reset()
        self.reason = 'repeated_model'
        return cruise
      return min(cruise, self.ceiling) if self.ceiling is not None else cruise
    if self.last_frame is not None and frame != self.last_frame + 1:
      self.reset()
    self.repeat_age = 0.
    target = curve_speed_target(model, cs.vEgo)
    if target is None:
      self.reset()
      self.reason = 'invalid_model'
      return cruise
    self.last_frame = frame
    target = min(cruise, target)
    if target < min(cs.vEgo, cruise) - .2:
      self.confirmations += 1
    else:
      self.confirmations = 0
    if self.ceiling is None:
      if self.confirmations < 3:
        self.reason = 'qualifying' if self.confirmations else 'straight'
        return cruise
      self.ceiling = min(cruise, cs.vEgo)
    delta = target - self.ceiling
    step = CURVE_RELEASE_ACCEL * dt if delta > 0. else CURVE_APPROACH_DECEL * dt
    self.ceiling += max(-step, min(step, delta))
    self.ceiling = max(MIN_CURVE_SPEED, min(cruise, self.ceiling))
    self.reason = 'release' if delta > 0. else 'curve'
    if self.ceiling >= cruise:
      self.ceiling = None
    return min(cruise, self.ceiling) if self.ceiling is not None else cruise
