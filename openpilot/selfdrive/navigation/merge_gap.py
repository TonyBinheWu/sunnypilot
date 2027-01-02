"""Into the lane beside us while the traffic there crawls: where the gap is, and how slowly we have to go to be beside it. Nobody is pushed aside.

Only for a lane of ours that ends. When to steer is decided by the lane change with its own checks (blind spot, corner radars, who comes from behind,
lines). Here a speed is given that never is higher than what the cruise wants: beside a vehicle we fall back until the gap behind it is there,
behind one we keep the distance that we need once we are in its lane.
"""
import json
import math
from pathlib import Path

from openpilot.selfdrive.carrot.bluetooth.model import atomic_json

FILE = Path('/dev/shm/carrot-parked-indicator/merge_speed.json')
JAM = 45 / 3.6          # m/s, faster traffic is no jam: then there are lanes to speed up
CAR = 4.7               # m
BESIDE = -CAR - 2., 2.  # m from our front bumper to the middle of a vehicle that is beside us
FRONT, FRONT_TIME = 5.5, .6  # m and s to the one ahead of the gap. The lane change itself wants 6 m at least
FALL_BACK = 1.4         # m/s that we are slower than the one beside us
OPEN_UP = .25           # 1/s, how quickly a distance that is too short opens
LEAST = 1.              # m/s, creeping on is fine, we never stand because of this alone
MAX_AGE = 1.


def speed(rows, place, v_ego):
  """m/s, or None when nothing holds us back. rows: (forward from the front bumper, right, speed or None), place: of ui/lane_suggestion.lane()."""
  if place is None or not math.isfinite(v_ego) or v_ego > JAM:
    return None
  cap = None
  for d, y, v in rows:
    a, b = place(max(0., min(d, 60.)))
    if v is None or not math.isfinite(v) or not 0. <= v < JAM or not min(a, b) - .3 < y < max(a, b) + .3:
      continue
    if BESIDE[0] < d < BESIDE[1]:
      wish = v - FALL_BACK
    elif 0. < d < FRONT + FRONT_TIME * v_ego:
      wish = v - OPEN_UP * (FRONT + FRONT_TIME * v_ego - d)
    else:
      continue
    cap = wish if cap is None else min(cap, wish)
  return None if cap is None else max(cap, LEAST)


def tell(value, now, path=FILE):
  atomic_json(path, {'time': now, 'speed': value})


def cap_kph(now, path=FILE):
  """For the planner of the speed. 0: none."""
  try:
    row = json.loads(path.read_bytes())
    age, value = now - row['time'], row['speed']
    return value * 3.6 if 0 <= age < MAX_AGE and isinstance(value, (int, float)) and LEAST <= value < JAM else 0.
  except (OSError, ValueError, KeyError, TypeError):
    return 0.
