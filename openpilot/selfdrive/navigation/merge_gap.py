"""Into the lane beside us when ours ends: where the gap is, and how slowly we have to go to be beside it. Nobody is pushed aside.

When to steer is decided by the lane change with its own checks (blind spot, corner radars, who comes from behind, lines). Here a speed is given that
never is higher than what the cruise wants. In a jam: beside a vehicle we fall back until the gap behind it is there, behind one we keep the distance
that we need once we are in its lane. Above 45 km/h: if somebody is in the way, whether a place comes sooner when we ease off by 5 or 11 km/h. If it
does not, the speed stays and the driver has to see to it.
"""
import json
import math
from pathlib import Path

from openpilot.selfdrive.carrot.bluetooth.model import atomic_json

from openpilot.selfdrive.ui.lane_suggestion import room

FILE = Path('/dev/shm/carrot-parked-indicator/merge_speed.json')
JAM = 45 / 3.6          # m/s, faster traffic is no jam: then there are lanes to speed up
CAR = 4.7               # m
BESIDE = -CAR - 2., 2.  # m from our front bumper to the middle of a vehicle that is beside us
FRONT, FRONT_TIME = 5.5, .6  # m and s to the one ahead of the gap. The lane change itself wants 6 m at least
FALL_BACK = 1.4         # m/s that we are slower than the one beside us
OPEN_UP = .25           # 1/s, how quickly a distance that is too short opens
LEAST = 1.              # m/s, creeping on is fine, we never stand because of this alone
MAX_AGE = 1.
# Above JAM: a little slower than when our lane began to end, if that gives a place sooner. Never faster, that is for the cruise and the driver
SLOWER = 1.5, 3.        # m/s, 5 and 11 km/h
EASE = 1.               # m/s², how the speed is taken back
FAR, STEP = 9., .5      # s looked ahead, a lane that ends is not much longer
WORTH = 1.5             # s that it has to be sooner for every m/s
FOLLOWED = 20.          # m, somebody this close behind us in our own lane: only the smaller step
FASTEST = 130 / 3.6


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


def opens_in(rows, place, v_ego, wish):
  """s until there is a place beside us when we ease to wish m/s, None when not in time. Everybody else goes on as now."""
  own, gone, t = v_ego, 0., 0.
  while t <= FAR:
    if room(place, [(d + v * t - gone, y, v) for d, y, v in rows], own, None) is not None:
      return t
    own = max(wish, own - EASE * STEP)
    gone += own * STEP
    t += STEP
  return None


class Fitting:
  """The speed for a place in the lane beside us, in a jam and above it."""
  def __init__(self):
    self.reset()

  def reset(self):
    self.began, self.step, self.cap, self.last = None, 0., None, None

  def update(self, now, rows, place, v_ego):
    """m/s, or None when nothing holds us back. To be asked while our lane ends and nobody has started to change lanes yet."""
    if place is None or not math.isfinite(v_ego) or v_ego > FASTEST:
      self.reset()
      return None
    if v_ego <= JAM and not (self.step and v_ego > JAM - SLOWER[-1]):
      self.reset()
      return speed(rows, place, v_ego)
    dt = 0. if self.last is None else min(max(now - self.last, 0.), .5)
    self.last = now
    if self.began is None:
      self.began = v_ego
    known = [(d, y, v) for d, y, v in rows if v is not None and math.isfinite(v)]
    # Measured beside or behind us without a speed: the same one as a target near it, else it goes as fast as we do
    known += [(d, y, v_ego) for d, y, v in rows if v is None and not any(abs(d - e) < 6. and abs(y - z) < 2. for e, z, _ in known)]
    found = {step: opens_in(known, place, v_ego, min(v_ego, self.began - step)) for step in (0., *SLOWER)}
    if found[0.] == 0.:
      self.step, self.cap = 0., None  # there is one
      return None
    followed = any(-FOLLOWED < d < -CAR and abs(y) < 1.5 for d, y, _ in known)
    able = [step for step in found if found[step] is not None and not (followed and step > SLOWER[0])]
    best = min(able, key=lambda step: found[step] + WORTH * step, default=None)
    if best is not None and (self.step not in able or found[best] + WORTH * best < found[self.step] + WORTH * self.step - 1.):
      self.step = best
    elif best is None:
      self.step = 0.  # nothing to be won by it, the driver has to see to it
    if not self.step:
      self.cap = None
      return None
    target = self.began - self.step
    self.cap = max(target, min(v_ego, self.cap if self.cap is not None else v_ego) - EASE * dt)
    return self.cap


def tell(value, now, path=FILE):
  atomic_json(path, {'time': now, 'speed': value})


def cap_kph(now, path=FILE):
  """For the planner of the speed. 0: none."""
  try:
    row = json.loads(path.read_bytes())
    age, value = now - row['time'], row['speed']
    return value * 3.6 if 0 <= age < MAX_AGE and isinstance(value, (int, float)) and LEAST <= value <= FASTEST else 0.
  except (OSError, ValueError, KeyError, TypeError):
    return 0.
