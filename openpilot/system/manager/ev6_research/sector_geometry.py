"""Provisional EV6 scan coordinates, not vehicle-frame targets or control inputs."""
import math

SPLIT = 20
PITCH_M = 0.5
STEP_DEG = 2.5


def project_sector(side, slot, raw):
  """Return estimated (forward, left) metres relative to the assumed scan origin.

  Assume 20 longitudinal cells followed by 36 angular bins. Use the centre
  of each bin. Absolute translation to a bumper or vehicle centre is unknown.
  """
  if side not in ("L", "R") or type(slot) is not int or not 0 <= slot < 56:
    return None
  if type(raw) is not int or not 0 < raw < 8000:
    return None
  distance = raw / 100
  centre = slot + 0.5 - SPLIT
  if slot < SPLIT:
    x, y = centre * PITCH_M, distance
  else:
    angle = math.radians(centre * STEP_DEG)
    x, y = distance * math.sin(angle), distance * math.cos(angle)
  return x, y if side == "L" else -y
