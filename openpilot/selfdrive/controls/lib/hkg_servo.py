"""Fits the angle servo, whose tables were measured on an EV6, to other torque steered Hyundai, Kia and Genesis cars.

Torque is a share of the controller's CAN limit. How much of it holds one degree of steering depends on that limit, on the
torque tune of the car (lateral acceleration at full torque) and on its steering ratio and wheelbase. All of these are known,
so the tables are scaled with them. The feedback gains get the same factor, which keeps the loop gain of the EV6.

This is an estimate, not a measurement. Other cars than the EV6 are therefore held to 85 km/h, and a car whose estimate is far
from the EV6 does not get the servo.
"""
import math

from opendbc.car.hyundai import kia_taco2
from opendbc.car.hyundai.values import CAR, CarControllerParams, HyundaiFlags, uses_ev6_adas_torque
from openpilot.selfdrive.controls.lib import ev6_angle_servo as servo

# KIA_EV6 in torque_data/params.toml and values.py, the car the tables belong to
EV6_LAT_ACCEL, EV6_NOMINAL_MAX = 3.2, 270
EV6_GEOMETRY = CAR.KIA_EV6.config.specs.wheelbase * CAR.KIA_EV6.config.specs.steerRatio
LOWEST, HIGHEST = 0.5, 2.0   # of the EV6's stiffness, both at their nominal limit


def _factors(CP):
  """Torque share compared with the EV6 at the nominal limits: (resistance, stiffness)"""
  if (CP.brand != 'hyundai' or CP.passive or CP.dashcamOnly or CP.notCar or str(CP.steerControlType) != 'torque'
      or CP.flags & HyundaiFlags.ANGLE_CONTROL or CP.lateralTuning.which() != 'torque'):
    return None
  if CP.carFingerprint == CAR.KIA_EV6:
    return 1., 1.
  geometry, lat_accel = CP.wheelbase * CP.steerRatio, CP.lateralTuning.torque.latAccelFactor
  if not (math.isfinite(geometry) and math.isfinite(lat_accel) and geometry > 0 and lat_accel > 0):
    return None
  resistance = EV6_LAT_ACCEL / lat_accel
  stiffness = resistance * EV6_GEOMETRY / geometry
  return (resistance, stiffness) if LOWEST <= stiffness <= HIGHEST else None


def supported(CP):
  try:
    return _factors(CP) is not None
  except Exception:
    return False


def measured(CP):
  """Only the EV6 has measured tables."""
  return CP.carFingerprint == CAR.KIA_EV6


def mode(CP, params):
  value = servo.read_mode(params) if supported(CP) else servo.OFF
  return value if measured(CP) or value == servo.OFF else servo.TO_85


def bands(CP, params):
  """Whether the speed bands set the CAN limit."""
  return params is not None and kia_taco2.enabled(CP, params)


def tables(CP, params=None):
  """params: the settings that change the CAN limit, None for the car's own limit."""
  tune = kia_taco2.saved_tune(params) if bands(CP, params) else None
  if measured(CP):
    if tune is None or tune.maximum == kia_taco2.DEFAULT_TUNE.maximum:
      return servo.EV6_TABLES
    resistance = stiffness = 1.
    nominal = EV6_NOMINAL_MAX
  else:
    resistance, stiffness = _factors(CP)
    nominal = CarControllerParams(CP).STEER_MAX
  custom = params.get_int("CustomSteerMax") if params is not None else 0

  def limit(speed):
    if tune is not None:
      maximum = kia_taco2.profile(CP, speed, tune).maximum
      return min(maximum, custom) if custom > 0 else maximum
    return custom if custom > 0 else nominal

  # From the limit the EV6 was measured with to the one of this car
  shares = [kia_taco2.canfd_maximum(v) / EV6_NOMINAL_MAX * nominal / limit(v) for v in servo.SPEEDS]
  return servo.Tables([k * stiffness * s for k, s in zip(servo.STIFFNESS, shares, strict=True)],
                      [k * resistance * s for k, s in zip(servo.VISCOUS, shares, strict=True)],
                      [k * resistance * s for k, s in zip(servo.FRICTION, shares, strict=True)],
                      [servo.ROLL * resistance * s for s in shares],
                      [stiffness * s for s in shares])


def geometry_ratio(CP):
  """Steering angle for the same curvature, compared with the EV6."""
  return 1. if measured(CP) else CP.wheelbase * CP.steerRatio / EV6_GEOMETRY


def name(CP):
  """Learned data belongs to one car and one torque scale. Empty: the EV6 with camera SCC, which had the file first."""
  if measured(CP):
    return "adas" if uses_ev6_adas_torque(CP) else ""
  return "".join(c for c in str(CP.carFingerprint).lower() if c.isalnum() or c == "_")
