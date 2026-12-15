"""Scene and driver-speed limits adapted from commaai/openpilot 83fa09bf8."""
import math
import numpy as np

from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX
from openpilot.cereal import log
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.selfdrive.controls.lib.curve_speed import CurveSpeed

J_CRUISE_BP = [0., 10., 25., 40.]
J_CRUISE_VALS = [1.6, 1.2, .8, .6]
PERSONALITY_BOOST = {
  log.LongitudinalPersonality.standard: (.15, .1),
  log.LongitudinalPersonality.aggressive: (.3, .2),
}


def get_cruise_accel(ceiling, speed, previous_cruise, previous_target, dt, *, force_decel=False):
  requested = np.clip(ceiling - speed, -1.2 if force_decel else -.5, ACCEL_MAX)
  step = np.interp(speed, J_CRUISE_BP, J_CRUISE_VALS) * dt
  return float(np.clip(requested, min(previous_cruise, previous_target) - step, previous_cruise + step))


class AccelBoost:
  def __init__(self, dt):
    self.plan_ahead = FirstOrderFilter(0., .3, dt, initialized=False)
    self.bias = FirstOrderFilter(0., 1., dt)

  def reset(self):
    self.plan_ahead.initialized = False
    self.bias.x = 0.

  def update(self, model, speed, personality, accel, *, eligible):
    # Keep actual model braking intact, including during a transition out of a clear road.
    x, t = model.position.x, model.position.t
    if (not eligible or model.action.shouldStop or accel <= 0. or not len(x) or len(t) != len(x)
        or not math.isfinite(x[-1]) or not math.isfinite(t[-1]) or t[-1] <= 0.):
      self.reset()
      return accel
    ahead = x[-1] / t[-1] - max(speed, 1.)
    gate = float(np.interp(self.plan_ahead.update(ahead), [-.5, 1.], [0., 1.]))
    bias, gain = PERSONALITY_BOOST.get(personality, (0., 0.))
    self.bias.x = min(self.bias.x, bias * gate)
    return accel + self.bias.update(bias * gate) + accel * gain * gate


class Autospeed:
  def __init__(self, dt):
    self.dt = dt
    self.curve = CurveSpeed(dt)
    self.boost = AccelBoost(dt)
    self.a_cruise = 0.

  def reset(self, accel):
    self.curve.reset()
    self.boost.reset()
    self.a_cruise = float(np.clip(accel, ACCEL_MIN, ACCEL_MAX))

  def update(self, model, roll, personality, speed, ceiling, previous, mpc_accel, source, mpc_stop, *, force_decel=False):
    if force_decel:
      ceiling = 0.
    curve = self.curve.update(model, roll)
    scene = self.boost.update(model, speed, personality, model.action.desiredAcceleration + curve,
                              eligible=(curve == 0. and not mpc_stop and speed < ceiling))
    self.a_cruise = get_cruise_accel(ceiling, speed, self.a_cruise, previous, self.dt, force_decel=force_decel)
    accel, source = min(((mpc_accel, source), (self.a_cruise, 'cruise'), (scene, 'e2e')), key=lambda c: c[0])
    stop = mpc_stop or model.action.shouldStop or (speed < .3 and self.a_cruise < .1)
    return float(np.clip(accel, ACCEL_MIN, ACCEL_MAX)), source, stop
