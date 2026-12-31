"""HKG torque profiles based on commaai/openpilot a8c957e9, bounded by local limits.

CAN-FD follows andy741217/carrotpilot angle-servo: 384 at low speed, 330 from 11 m/s on, with a smooth change between 7 and
11 m/s. Torque is given up as fast as there (10 per frame below 11 m/s). Its driver allowance (350) and its rise of 10 exceed
what our Panda accepts, so the allowance stays and the rise is held to PandaRise: up to 4 at low speed without a hand on the wheel.
"""
import json
import math
from typing import NamedTuple

from opendbc.car.hyundai.values import CAR, HyundaiFlags, uses_ev6_adas_torque


class TorqueBand(NamedTuple):
  maximum: int
  up: int
  down: int


FD_LOW = TorqueBand(384, 2, 10)
FD_HIGH = TorqueBand(330, 2, 3)
TAPER_START, TAPER_END = 7., 11.  # m/s
FACTORY = TorqueBand(270, 2, 3)

# CAN-FD: on by default, adjustable per speed. Classic CAN keeps its own opt-in switch.
SWITCH, VALUES, CLASSIC_SWITCH = "SteerSpeedBands", "SteerSpeedBandValues", "KiaTaco2Torque"
SPEEDS = (7., 28 / 3.6, 32 / 3.6, 35 / 3.6, 38 / 3.6, 11.)  # m/s, shown as 25, 28, 32, 35, 38 and 40 km/h


class Tune(NamedTuple):
  """One value per entry of SPEEDS. The maximum is interpolated, the ramps hold until the next speed."""
  maximum: tuple
  up: tuple
  down: tuple


DEFAULT_TUNE = Tune((384, 374, 358, 347, 336, 330), (4, 4, 4, 3, 3, 2), (10, 10, 10, 10, 10, 3))
# What may be set. The rise is what Panda accepts at that speed, giving up torque must not get slower than 3.
TUNE_RANGE = Tune(((150, 384),) * 6, ((1, 4),) * 5 + ((1, 2),), ((3, 10),) * 6)
CALM_TORQUE, CALM_FRAMES = 120, 20

CLASSIC_SMALL = TorqueBand(255, 3, 7)
CLASSIC_ALT = TorqueBand(270, 2, 3)
CLASSIC_DEFAULT = TorqueBand(384, 3, 7)

# Do not enroll future platforms by name. The live protocol may also be
# angle-based on a normally torque-controlled platform.
KIA_TORQUE = frozenset({
  CAR.KIA_FORTE, CAR.KIA_K5_2021, CAR.KIA_K5_HEV_2020, CAR.KIA_K5_DL3_24, CAR.KIA_K5_DL3_24_HEV,
  CAR.KIA_K8_HEV_1ST_GEN, CAR.KIA_NIRO_EV, CAR.KIA_NIRO_EV_2ND_GEN, CAR.KIA_NIRO_PHEV, CAR.KIA_NIRO_PHEV_2022,
  CAR.KIA_NIRO_HEV_2021, CAR.KIA_NIRO_HEV_2ND_GEN, CAR.KIA_OPTIMA_G4, CAR.KIA_OPTIMA_G4_FL, CAR.KIA_OPTIMA_H,
  CAR.KIA_OPTIMA_H_G4_FL, CAR.KIA_SELTOS, CAR.KIA_SPORTAGE_5TH_GEN, CAR.KIA_SORENTO, CAR.KIA_SORENTO_4TH_GEN,
  CAR.KIA_SORENTO_2024, CAR.KIA_SORENTO_HEV_4TH_GEN, CAR.KIA_STINGER, CAR.KIA_STINGER_2022, CAR.KIA_CEED,
  CAR.KIA_EV4, CAR.KIA_EV6, CAR.KIA_CARNIVAL_4TH_GEN, CAR.KIA_MOHAVE, CAR.KIA_K5, CAR.KIA_K5_HEV, CAR.KIA_K5_HEV_2022,
  CAR.KIA_K7, CAR.KIA_K7_HEV, CAR.KIA_K7_PE, CAR.KIA_K7_HEV_PE, CAR.KIA_K9, CAR.KIA_EV_SK3, CAR.KIA_EV3, CAR.KIA_PV5, CAR.KIA_RAY_EV,
})


# Hyundai and Genesis: CAN-FD only. Their classic CAN limits differ per car and stay with CarControllerParams.
HKG_TORQUE = KIA_TORQUE | {c for c in CAR if not c.name.startswith('KIA_') and c.config.flags & HyundaiFlags.CANFD
                           and not c.config.flags & HyundaiFlags.ANGLE_CONTROL}


def canfd_maximum(speed: float) -> int:
  fraction = min(max((speed - TAPER_START) / (TAPER_END - TAPER_START), 0.), 1.)
  return int(FD_LOW.maximum - (FD_LOW.maximum - FD_HIGH.maximum) * fraction)


def supported(cp) -> bool:
  if cp.brand != 'hyundai' or cp.carFingerprint not in HKG_TORQUE:
    return False
  if (cp.carFingerprint == CAR.HYUNDAI_IONIQ_5 and cp.flags & HyundaiFlags.CANFD_HDA2 and cp.flags & HyundaiFlags.CAMERA_SCC):
    return False  # the controller holds its camera LFA path to the base limit
  if (cp.steerControlType != 'torque'
      or cp.flags & (HyundaiFlags.ANGLE_CONTROL | HyundaiFlags.ALT_LIMITS_2) or cp.passive or cp.dashcamOnly or cp.notCar):
    return False
  return bool(cp.flags & HyundaiFlags.CANFD) == bool(CAR(cp.carFingerprint).config.flags & HyundaiFlags.CANFD)


def parse(text) -> Tune:
  """The saved values. Anything odd means the defaults."""
  try:
    data = json.loads(text)
    tune = Tune(*(tuple(data[name]) for name in Tune._fields))
    if all(len(row) == len(limits) and all(type(v) is int and low <= v <= high for v, (low, high) in zip(row, limits, strict=True))
           for row, limits in zip(tune, TUNE_RANGE, strict=True)):
      return tune
  except (ValueError, KeyError, TypeError):
    pass
  return DEFAULT_TUNE


def switch(cp) -> str:
  return SWITCH if cp.flags & HyundaiFlags.CANFD else CLASSIC_SWITCH


def enabled(cp, params) -> bool:
  if not supported(cp):
    return False
  try:
    return params.get_bool(switch(cp))
  except Exception:  # params library from before the setting existed
    return uses_ev6_adas_torque(cp)


def saved_tune(params) -> Tune:
  try:
    return parse(params.get(VALUES))
  except Exception:
    return DEFAULT_TUNE


class PandaRise:
  """The fastest rise Panda accepts now, see hyundai_canfd_steering_tx_check. A refused message would stop the steering until the
  command is back at zero, and Panda sees the driver first. So more than 2 needs a while without a hand on the wheel."""
  def __init__(self):
    self.calm = 0

  def update(self, cs) -> int:
    self.calm = self.calm + 1 if abs(cs.steeringTorque) <= CALM_TORQUE and not cs.steeringPressed else 0
    wheels = [v * 3.6 for v in (cs.wheelSpeeds.fl, cs.wheelSpeeds.fr, cs.wheelSpeeds.rl, cs.wheelSpeeds.rr)]
    if self.calm < CALM_FRAMES or not all(map(math.isfinite, wheels)) or min(wheels) < 2 or max(wheels) - min(wheels) > 2:
      return 2
    return 2 + math.ceil(2 * min(max(39 - max(wheels), 0), 10) / 10)


def profile(cp, raw_speed: float, tune: Tune = DEFAULT_TUNE) -> TorqueBand:
  if cp.flags & HyundaiFlags.CANFD and tune != DEFAULT_TUNE:
    if not raw_speed >= 0:  # also NaN: the values with the least torque
      raw_speed = SPEEDS[-1]
    row = max(sum(raw_speed >= v for v in SPEEDS) - 1, 0)
    if row == len(SPEEDS) - 1:
      maximum = tune.maximum[-1]
    else:
      low, high = SPEEDS[row:row + 2]
      share = max(raw_speed - low, 0.) / (high - low)
      maximum = int(tune.maximum[row] + (tune.maximum[row + 1] - tune.maximum[row]) * share)
    return TorqueBand(maximum, tune.up[row], tune.down[row])
  if cp.flags & HyundaiFlags.CANFD:
    if not 0 <= raw_speed < TAPER_END:
      return FD_HIGH
    return FD_LOW._replace(maximum=canfd_maximum(raw_speed), up=tune.up[max(sum(raw_speed >= v for v in SPEEDS) - 1, 0)])
  if cp.carFingerprint in (CAR.KIA_FORTE, CAR.KIA_NIRO_PHEV, CAR.KIA_OPTIMA_H, CAR.KIA_OPTIMA_H_G4_FL, CAR.KIA_SORENTO):
    return CLASSIC_SMALL
  return CLASSIC_ALT if cp.flags & HyundaiFlags.ALT_LIMITS else CLASSIC_DEFAULT
