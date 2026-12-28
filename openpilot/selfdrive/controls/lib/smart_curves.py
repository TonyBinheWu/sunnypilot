"""Slow down ahead of a bend for the small driving model on the device: SCC-V and SCC-M.

The states and thresholds of the vision part are those of sunnypilot's Smart Cruise Control (MIT),
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.
"""
import math

import numpy as np

MIN_SPEED = 20 / 3.6             # m/s, neither part slows the car below this
ENTER, ABORT = 1.3, 1.1          # m/s², predicted lateral acceleration
TURNING, LEAVING, FINISHED = 1.6, 1.3, 1.1  # m/s², current lateral acceleration
LATERAL_LIMIT = 2.               # m/s²
HORIZON = 4.                     # s to reach the speed of the bend
ENTER_DECEL = ([1.3, 3.], [-.2, -1.])
TURN_ACCEL = ([1.5, 2.3, 3.], [.5, 0., -.4])
LEAVE_ACCEL = .5
MIN_ACCEL = -1.2                 # m/s²
JERK, RELEASE_JERK = 1., .8      # m/s³
RELEASED = 1.                    # m/s² above which the limit no longer matters


def small_model(sm):
  """The model that drives runs on the device itself, not on an external GPU."""
  return str(sm['modelV2'].actionModelSource) == 'internal'


class VisionCurve:
  def __init__(self):
    self.state = 'enabled'

  def reset(self):
    self.state = 'enabled'

  def update(self, speed, curvature, speeds, yaw_rates):
    """Acceleration toward a comfortable speed for the predicted bend, or None."""
    if not len(speeds) or len(speeds) != len(yaw_rates):
      self.reset()
      return None
    ahead = float(np.max(np.abs(np.asarray(yaw_rates)) * np.asarray(speeds)))
    current = speed ** 2 * abs(curvature)
    if not (math.isfinite(ahead) and math.isfinite(current)):
      self.reset()
      return None

    if self.state == 'enabled':
      if speed > MIN_SPEED and ahead >= ENTER:
        self.state = 'entering'
    elif self.state == 'entering':
      if current >= TURNING:
        self.state = 'turning'
      elif ahead < ABORT:
        self.state = 'enabled'
    elif self.state == 'turning':
      if current <= LEAVING:
        self.state = 'leaving'
    elif current >= TURNING:
      self.state = 'turning'
    elif current < FINISHED:
      self.state = 'enabled'

    if self.state == 'enabled':
      return None
    if self.state == 'entering':
      wish = float(np.interp(ahead, *ENTER_DECEL))
    elif self.state == 'turning':
      wish = float(np.interp(current, *TURN_ACCEL))
    else:
      wish = LEAVE_ACCEL
    target = max(MIN_SPEED, speed * math.sqrt(LATERAL_LIMIT / max(ahead, 1e-3)))
    return wish + (target - speed) / HORIZON


class SmartCurves:
  """The lower request of both parts, with a bounded change. It never asks for more than the other limits allow."""
  def __init__(self, dt):
    self.dt = dt
    self.vision = VisionCurve()
    self.reset()

  def reset(self):
    self.vision.reset()
    self.accel, self.reason = None, ''

  def update(self, sm, previous, *, vision, map_cap, enabled):
    """(acceleration, reason) or None. map_cap is the speed the map allows here in m/s, None without one."""
    speed = sm['carState'].vEgo
    if not enabled or not small_model(sm):
      self.reset()
      return None
    requests = []
    if vision:
      model = sm['modelV2']
      request = self.vision.update(speed, sm['controlsState'].curvature, model.velocity.x, model.orientationRate.z)
      if request is not None:
        requests.append((request, 'e2eCurve'))
    else:
      self.vision.reset()
    if map_cap is not None:
      requests.append((max(map_cap, MIN_SPEED) - speed, 'mapCurve'))

    if requests:
      target, self.reason = min(requests)
      target = max(MIN_ACCEL, target)
      start = min(previous, RELEASED) if self.accel is None else self.accel
      self.accel = float(np.clip(target, start - JERK * self.dt, start + RELEASE_JERK * self.dt))
    elif self.accel is not None:
      self.accel += RELEASE_JERK * self.dt
    if self.accel is None or not requests and self.accel > RELEASED:
      self.accel, self.reason = None, ''
      return None
    return self.accel, self.reason
