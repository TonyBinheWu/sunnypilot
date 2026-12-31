"""Steering angle servo for the torque controlled EV6 EPS.

The 2022 EV6 EPS only takes torque, so the angle loop runs here: the model's curvature becomes a steering angle, and this
turns the angle into torque with a measured model of the EPS (stiffness, viscous and dry friction) plus feedback.

Identified and tuned on hands-off driving, from standstill to 85 km/h with measured values, above that in simulation only.
It is off by default, the param Ev6AngleServo (Carrot Web, Steering Feel) turns it on from the next start of the car.
"""
import functools
import math
import os
from typing import NamedTuple

import numpy as np

PARAM = "Ev6AngleServo"
OFF, TO_85, TO_125 = 0, 1, 2
# The switches before the param existed. They set the param once, see migrate_switch
SWITCH, ONLY_TO_85 = "/data/ev6_angle_servo", "/data/ev6_servo_85"

# From 15 m/s on measured on the device over many drives (tools/ev6/steer_fit.py), with curves up to 14 degrees.
# On highways the angle stays within about a degree, too little to measure stiffness. The last two columns are chosen in a simulation of
# model, car and EPS that reproduces the wobble measured at 107 and 115 km/h with and without damping: as steady as the original controller
SPEEDS = [4.0, 6.5, 9.5, 12.5, 15.5, 18.5, 21.0, 23.3, 26.5, 30.0]
STIFFNESS = [0.0026, 0.0051, 0.0061, 0.0152, 0.0170, 0.0193, 0.0211, 0.0263, 0.036, 0.045]   # torque per degree
VISCOUS = [0.0025, 0.0039, 0.0040, 0.0069, 0.0066, 0.0060, 0.0040, 0.0040, 0.0040, 0.0040]     # torque per degree/s
FRICTION = [0.025, 0.039, 0.049, 0.047, 0.0405, 0.035, 0.040, 0.045, 0.050, 0.055]           # torque
ROLL = 2.0                                                                     # torque per rad


class Tables(NamedTuple):
  """One value per entry of SPEEDS. Other cars get theirs from hkg_servo.py."""
  stiffness: list
  viscous: list
  friction: list
  roll: list
  gain: list      # of the feedback


EV6_TABLES = Tables(STIFFNESS, VISCOUS, FRICTION, [ROLL] * len(SPEEDS), [1.0] * len(SPEEDS))

KP, KD, KI = 0.036, 0.0008, 0.02   # torque per degree, per degree/s, per degree*s
GAIN_SPEEDS, GAIN = [4.0, 8.0, 14.0, 19.0, 23.0, 28.0], [0.7, 1.0, 1.3, 1.15, 0.95, 1.05]  # above 1.2 it hunts at speed if the EPS is slow
MAX_TARGET_RATE = 100.0            # degree/s, a guard against a jumping target while creeping
FRICTION_SCALE, FRICTION_RATE, FRICTION_ERROR = 0.75, 4.5, 6.0
ACTUATOR_FRAMES = 12               # torque leads the angle by this much
RATE_CUTOFF_HZ = 7.0
INTEGRAL_LIMIT = 0.25

# The original controller takes over from 125 to 130 km/h. Below 4 m/s the values of 4 m/s fit as well
BLEND_SPEEDS, BLEND_SPEEDS_85, BLEND = [34.7, 36.1], [23.5, 25.0], [1.0, 0.0]
BLEND_SPEEDS_CUSTOM = [60 / 3.6, 75 / 3.6]  # next to a custom torque tune, which keeps the higher speeds

WINDOW = np.convolve(np.ones(15), np.ones(15))
WINDOW /= WINDOW.sum()
HALF = len(WINDOW) // 2
BUFFER = 160
BLEND_IN_SECONDS = 0.3


def mode_from_files():
  if not os.path.exists(SWITCH):
    return OFF
  return TO_85 if os.path.exists(ONLY_TO_85) else TO_125


def read_mode(params=None):
  """Read once when the controller starts, so it cannot change while driving."""
  try:
    if params is None:
      from openpilot.common.params import Params
      params = Params()
    value = params.get(PARAM)
  except Exception:  # params library from before the param existed
    value = None
  if value is None:
    return mode_from_files()
  return value if value in (TO_85, TO_125) else OFF


def migrate_switch(params):
  """Before the manager fills in defaults: keep what the switch files said."""
  try:
    if params.get(PARAM) is None:
      params.put(PARAM, mode_from_files())
  except Exception:  # params library from before the param existed
    pass


def blend_speeds(mode):
  return BLEND_SPEEDS_85 if mode == TO_85 else BLEND_SPEEDS


def interp(x, xs, ys):
  """np.interp for one number, several times faster. This runs 100 times a second on a busy core."""
  if x <= xs[0]:
    return ys[0]
  for i in range(1, len(xs)):
    if x <= xs[i]:
      return ys[i - 1] + (ys[i] - ys[i - 1]) * (x - xs[i - 1]) / (xs[i] - xs[i - 1])
  return ys[-1]


def weight(speed, speeds=BLEND_SPEEDS):
  return interp(speed, speeds, BLEND)


def clip(x, low, high):
  return min(max(x, low), high)


@functools.lru_cache(maxsize=8)
def history_weights(delay, dt):
  """Rows that turn the last BUFFER targets into: setpoint, its rate, lead, its rate."""
  def average(frames_ago):
    """Centered `frames_ago` back. The newest target stands in for those still to come."""
    row = np.zeros(BUFFER)
    np.add.at(row, np.minimum(BUFFER - 1, BUFFER - 1 - frames_ago + np.arange(-HALF, HALF + 1)), WINDOW)
    return row

  ahead = delay - ACTUATOR_FRAMES
  return np.array([average(delay), (average(delay - 3) - average(delay + 3)) / (6 * dt),
                   average(ahead), (average(ahead - 6) - average(ahead + 6)) / (12 * dt)])


class AngleServo:
  """Angles in degrees without the sensor offset, torque in -1..1, both left positive."""
  def __init__(self, dt=0.01, stiffness=None, tables=EV6_TABLES):
    self.dt = dt
    self.tables = tables
    self.stiffness = tables.stiffness if stiffness is None else stiffness  # may be learned, see ev6_servo_learning.py
    self.targets = np.zeros(2 * BUFFER)  # written twice, so the last BUFFER are always in one piece
    self.position = 0
    self.alpha = dt / (dt + 1 / (2 * math.pi * RATE_CUTOFF_HZ))
    self.reset()

  def reset(self, angle=None):
    self.integral = 0.0
    self.rate = 0.0
    self.previous = None
    if angle is not None:
      self.targets.fill(angle)

  def feed(self, target):
    """Every frame, also while inactive, so the history is right when steering starts."""
    self.targets[self.position] = self.targets[self.position + BUFFER] = target
    self.position = (self.position + 1) % BUFFER

  def update(self, angle, speed, roll, delay_frames, freeze):
    """delay_frames: how long after the request the model expects the car to follow."""
    delay = int(clip(delay_frames, 1, BUFFER - HALF - 8))
    recent = self.targets[self.position:self.position + BUFFER]
    setpoint, setpoint_rate, lead, lead_rate = (history_weights(delay, self.dt) @ recent).tolist()
    lead_rate = clip(lead_rate, -MAX_TARGET_RATE, MAX_TARGET_RATE)

    if self.previous is not None:
      self.rate += ((angle - self.previous) / self.dt - self.rate) * self.alpha
    self.previous = angle
    error = setpoint - angle

    gain = interp(speed, GAIN_SPEEDS, GAIN) * interp(speed, SPEEDS, self.tables.gain)
    friction = FRICTION_SCALE * interp(speed, SPEEDS, self.tables.friction) * math.tanh((lead_rate + FRICTION_ERROR * error) / FRICTION_RATE)
    feedforward = interp(speed, SPEEDS, self.stiffness) * lead + interp(speed, SPEEDS, self.tables.viscous) * lead_rate + \
      interp(speed, SPEEDS, self.tables.roll) * roll + friction
    feedback = gain * (KP * error + KD * (setpoint_rate - self.rate))
    if not freeze and abs(feedforward + feedback + self.integral) < 1.0:
      self.integral = clip(self.integral + gain * KI * error * self.dt, -INTEGRAL_LIMIT, INTEGRAL_LIMIT)
    return clip(feedforward + feedback + self.integral, -1.0, 1.0), setpoint
