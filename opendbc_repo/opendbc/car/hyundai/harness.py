"""Recognize Hyundai/Kia/Genesis traffic and check the CAN-FD harness selection.

The startup fingerprint shows which physical bus carries the vehicle messages. It
does not show where the connector is installed, and an LKAS message on bus 1 alone
does not prove that SCC was rewired. So a selection is only corrected when it cannot
work at all: its vehicle bus is silent while the other one is complete.
"""
from opendbc.car.hyundai.hyundaicanfd import CanBus

# Address -> length. Sent by the vehicle itself on every supported CAN-FD platform.
CANFD_VEHICLE = {0xA0: 24, 0xEA: 24, 0x175: 24}  # WHEEL_SPEEDS, MDPS, TCS
# ESP12, MDPS12, EMS11, WHL_SPD11, CLU11
CLASSIC_VEHICLE = {0x220: 8, 0x251: 8, 0x316: 8, 0x386: 8, 0x4F1: 4}
LKAS = {0x50: 16, 0x110: 32}


def _matches(messages, expected):
  return sum(messages.get(addr) == length for addr, length in expected.items())


def is_hkg_traffic(fingerprint) -> bool:
  return any(_matches(messages, CANFD_VEHICLE) >= 2 or _matches(messages, CLASSIC_VEHICLE) >= 3
             for messages in fingerprint.values())


def selection_works(fingerprint, can: CanBus) -> bool:
  """False only when the other bus proves that the selected vehicle bus is wrong."""
  selected = fingerprint.get(can.ECAN, {})
  other = fingerprint.get(can.ACAN, {})
  return any(addr in selected for addr in CANFD_VEHICLE) or _matches(other, CANFD_VEHICLE) < len(CANFD_VEHICLE)


def correction(fingerprint, can: CanBus) -> dict[str, int]:
  """Settings for the observed wiring, or nothing when it stays ambiguous."""
  if selection_works(fingerprint, can):
    return {}
  if can.ACAN == can.offset + 1:
    # Vehicle bus is 1: unmodified HDA II wiring. The camera must confirm it.
    if _matches(fingerprint.get(can.CAM, {}), LKAS):
      return {"HyundaiCameraSCC": 0, "CanfdHDA2": 2}
  elif not _matches(fingerprint.get(can.offset + 1, {}), LKAS):
    # Vehicle bus is 0 and no HDA II steering message is behind the radar connector.
    return {"CanfdHDA2": 0}
  return {}
