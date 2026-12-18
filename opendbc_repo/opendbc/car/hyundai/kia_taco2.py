"""Kia torque profiles based on commaai/openpilot a8c957e9, bounded by local limits."""
from typing import NamedTuple

from opendbc.car.hyundai.values import CAR, HyundaiFlags


class TorqueBand(NamedTuple):
  maximum: int
  up: int
  down: int


FD_LOW = TorqueBand(384, 10, 10)
FD_HIGH = TorqueBand(330, 2, 3)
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


def supported(cp) -> bool:
  if (cp.brand != 'hyundai' or cp.carFingerprint not in KIA_TORQUE or cp.steerControlType != 'torque'
      or cp.flags & (HyundaiFlags.ANGLE_CONTROL | HyundaiFlags.ALT_LIMITS_2) or cp.passive or cp.dashcamOnly or cp.notCar):
    return False
  return bool(cp.flags & HyundaiFlags.CANFD) == bool(CAR(cp.carFingerprint).config.flags & HyundaiFlags.CANFD)


def profile(cp, raw_speed: float) -> TorqueBand:
  if cp.flags & HyundaiFlags.CANFD:
    return FD_LOW if 0 <= raw_speed < 11. else FD_HIGH
  if cp.carFingerprint in (CAR.KIA_FORTE, CAR.KIA_NIRO_PHEV, CAR.KIA_OPTIMA_H, CAR.KIA_OPTIMA_H_G4_FL, CAR.KIA_SORENTO):
    return CLASSIC_SMALL
  return CLASSIC_ALT if cp.flags & HyundaiFlags.ALT_LIMITS else CLASSIC_DEFAULT
