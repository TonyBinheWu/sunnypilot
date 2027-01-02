"""How one drives in Taiwan, as far as it only means to go a little slower or to keep more room. Four switches, all off by default:

JunctionClear   traffic ahead stands and there is no room for us behind it beyond the junction: stop before it. Only at junctions with traffic lights.
TunnelRules     in a tunnel of more than a kilometre: more distance to the vehicle ahead, and nobody is passed (auto_lane_change.py).
MotorcycleCare  motorcycles that gathered in front of us at the light go first, beside them we start gently, and behind them there is more distance.
ExitQueue       the queue for our exit is joined at its end (auto_lane_change.py), for that we come down to 80 km/h.

What comes out is a speed that is never higher than the cruise wants and a time to keep, for the planner (upstream_planner.py). Nothing here brakes
for an obstacle or takes the place of the planner's own following and stopping. The gas pedal always goes first.
"""
import json
import math
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation import courtesy

FILE = Path('/dev/shm/carrot-road-manners.json')
JUNCTION, TUNNEL, BIKES, QUEUE = PARAMS = 'JunctionClear', 'TunnelRules', 'MotorcycleCare', 'ExitQueue'
MAX_AGE = 1.
STAND = 0.                 # m/s, the planner stands still
# ---- junctions
STOP_LINE = 6.             # m before the edge of the other road: the crossing for pedestrians and the line, and the map is some metres off
LIGHT = 25.                # m between the junction and a traffic light of the map
BRAKE, MOST_BRAKE = 1.2, 1.8  # m/s² that it is planned with, and above which we rather go on
STILL, STILL_FOR, STILL_SLOW, SLOW = 1., .3, 1.5, 4.  # m/s and s that the one ahead stands. Below SLOW longer: he may just start at a green light
GOES, FREE = 4., 1.        # m/s of the one ahead, and m of room beyond the junction, for going on
LONGEST = 90.              # s
# ---- tunnels
LONG, AHEAD, ASIDE = 1000., 300., 8.  # m: of the tunnel, before its mouth, beside its middle
TUNNEL_TIME = 2.2          # s, 50 m at 80 km/h
LEFT_FOR, FARTHEST = 3., 16000.  # s in the open until it is over, m of the longest tunnel and some more
# ---- motorcycles
IN_FRONT = .3, 6., 1.5     # m from our bumper, from where to where, and m to each side
AROUND = -1., 10., 2.8
GENTLE = 15 / 3.6
TOWN = 60 / 3.6
BIKE_TIME, BIKE_AHEAD = .3, 30.  # s more, m
SEEN, LOST = .3, .8        # s
# ---- the queue
QUEUE_SPEED = 80 / 3.6
EASE = .15                 # s of following time per second


class Junctions:
  def __init__(self):
    self.at = self.since = None
    self.brake, self.still = BRAKE, None
    self.passed = []       # where the driver or the time decided to go on

  def update(self, now, speed, driven, places, lights, lead, gas):
    """m/s or None. places: [(from, to)] of junctions and lights: both in metres of driven, from our front bumper. lead: (distance, speed) or None."""
    self.passed = [p for p in self.passed if p > driven - 30.]
    self.still = None if lead is None or lead[1] > STILL else now if self.still is None else self.still
    if self.at is not None:
      a, b = self.at
      near = [p for p in places if abs(p[0] - a) < 12.]
      if near:  # the map places it anew every second
        a, b = self.at = min(near, key=lambda p: abs(p[0] - a))
      room = lead is None or lead[1] > GOES or lead[0] - courtesy.GAP - courtesy.LENGTH > b - driven + FREE
      if gas or now - self.since > LONGEST or a - driven < 1.:
        self.passed.append(a)
        self.at = None
      elif room:
        self.at = None
    if self.at is None and not gas and self.still is not None and now - self.still >= (STILL_SLOW if speed < SLOW else STILL_FOR) and speed < courtesy.SLOW:
      for a, b in places:
        ahead = a - driven
        if ahead < STOP_LINE or any(abs(a - p) < 20. for p in self.passed) or not any(a - LIGHT < light < b + LIGHT for light in lights):
          continue
        found = courtesy.keep_clear((ahead, b - driven), speed, lead)
        if found is not None and speed ** 2 / (2 * max(.1, ahead - STOP_LINE)) < MOST_BRAKE and ahead < max(25., speed * 6):
          self.at, self.since = (a, b), now
          self.brake = max(BRAKE, speed ** 2 / (2 * max(.1, ahead - STOP_LINE)))
          break
    if self.at is None:
      return None
    left = self.at[0] - driven - STOP_LINE
    return min(math.sqrt(2 * self.brake * left), .25 + .7 * left) if left > .15 else STAND  # the last metres gently


def long_tunnel(world, lat, lon, heading):
  """Whether we are in a tunnel of more than a kilometre or just before it. world: scene_world.World"""
  if world is None or not len(world.tunnels):
    return False
  metres = 111319.49
  here = np.array([(lat - world.lat) * metres, (lon - world.lon) * metres * math.cos(math.radians(lat))])
  forward = np.array([math.cos(heading), math.sin(heading)])
  for number in np.unique(world.tunnels[:, 5]):
    rows = world.tunnels[world.tunnels[:, 5] == number].astype(float)
    a, d = rows[:, :2], rows[:, 2:4] - rows[:, :2]
    length = np.maximum(np.hypot(*d.T), 1e-6)
    whole = float(length.sum())
    if whole < LONG and not (rows[0, 6] and whole > LONG / 2):  # it goes on where the map is not loaded
      continue
    for point in (here, here + forward * AHEAD / 2, here + forward * AHEAD):
      t = np.clip(((point - a) * d).sum(axis=1) / length ** 2, 0, 1)
      apart = np.hypot(*(a + t[:, None] * d - point).T)
      near = int(apart.argmin())
      along = abs(float(np.dot(d[near] / length[near], forward)))
      if apart[near] < ASIDE + rows[near, 4] and along > .85:
        return True
  return False


class Tunnels:
  """Without a fix in the tunnel the map says nothing. We are in it until the map has us in the open again."""
  def __init__(self):
    self.inside, self.open, self.entered = False, None, 0.

  def update(self, now, found, driven):
    """found: long_tunnel() of a fresh place, None without one."""
    if found:
      if not self.inside:
        self.entered = driven
      self.inside, self.open = True, None
    elif self.inside:
      if found is False:
        self.open = now if self.open is None else self.open
      if self.open is not None and now - self.open > LEFT_FOR or driven - self.entered > FARTHEST:
        self.inside, self.open = False, None
    return self.inside


class Bikes:
  def __init__(self):
    self.front = self.beside = self.ahead = None  # since when
    self.until = {}

  def _held(self, name, there, now):
    since = getattr(self, name)
    if there:
      since = now if since is None else since
      setattr(self, name, since)
      if now - since >= SEEN:
        self.until[name] = now + LOST
    elif now > self.until.get(name, -1e9):
      setattr(self, name, None)
    return now < self.until.get(name, -1e9)

  def update(self, now, speed, objects, gas):
    """(m/s or None, s more distance). objects: (kind, forward, right, ...) from our front bumper."""
    bikes = [(o[1], o[2]) for o in objects if o[0] in ('motorcycle', 'bicycle')]
    def zone(low, high, side):
      return any(low < d < high and abs(y) < side for d, y in bikes)
    front, beside = self._held('front', zone(*IN_FRONT), now), self._held('beside', zone(*AROUND), now)
    ahead = self._held('ahead', zone(0., BIKE_AHEAD, 1.8), now)
    cap = None
    if not gas:
      if front and speed < .5:
        cap = STAND        # he goes first
      elif beside and speed < GENTLE + 1.:
        cap = GENTLE
    return cap, BIKE_TIME if ahead and speed < TOWN else 0.


class Manners:
  def __init__(self, params, tell=None):
    self.params, self.read_at, self.on = params, -1e9, dict.fromkeys(PARAMS, False)
    self.junctions, self.tunnels, self.bikes = Junctions(), Tunnels(), Bikes()
    self.tell, self.told = tell or write, False
    self.tunnel = False    # for auto_lane_change.py
    self.value = None

  def read(self, now):
    """Before the map is asked. Returns whether anything is switched on."""
    if now - self.read_at >= 1.:
      self.read_at, self.on = now, {name: self.params.get_bool(name) for name in PARAMS}
    return any(self.on.values())

  def update(self, now, car, lead, places, lights, driven, objects, found_tunnel, queue):
    """car: carState or None, queue: whether the queue of our exit is beside us and has no room yet."""
    caps, more, least = [], 0., 0.
    self.tunnel = self.tunnels.update(now, found_tunnel, driven) and self.on[TUNNEL]
    if car is not None and car.canValid and str(car.gearShifter) == 'drive':
      speed, gas = max(0., float(car.vEgo)), bool(car.gasPressed)
      if self.on[JUNCTION] and (cap := self.junctions.update(now, speed, driven, places, lights, lead, gas)) is not None:
        caps.append((cap, 'junctionClear'))
      if self.on[BIKES]:
        cap, more = self.bikes.update(now, speed, objects, gas)
        if cap is not None:
          caps.append((cap, 'motorcycles'))
      if self.on[QUEUE] and queue and not gas and speed > QUEUE_SPEED - 3.:
        caps.append((QUEUE_SPEED, 'exitQueue'))
      least = TUNNEL_TIME if self.tunnel else 0.
    cap, why = min(caps, default=(None, ''))
    self.value = {'time': now, 'cap': None if cap is None else round(cap, 2), 'why': why, 'least': least, 'more': more}
    if cap is not None or least or more or self.told:
      self.tell(self.value)
      self.told = bool(cap is not None or least or more)  # once more when it is over
    return self.value


def write(value, path=FILE):
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
  atomic_json(path, value)


class Reader:
  """For the planner. Old or odd data is no data."""
  def __init__(self, dt, path=FILE):
    self.path, self.dt, self.cap, self.why, self.extra = path, dt, None, '', 0.

  def update(self, now, t_follow):
    """Returns the time to keep. Afterwards cap (m/s or None) and why are those of now."""
    self.cap, self.why, least, more = None, '', 0., 0.
    try:
      row = json.loads(self.path.read_bytes())
      if 0 <= now - row['time'] < MAX_AGE:
        cap, least, more = row['cap'], float(row['least']), float(row['more'])
        if cap is not None and math.isfinite(cap) and 0. <= cap < 50.:
          self.cap, self.why = float(cap), str(row['why'])
    except (OSError, ValueError, KeyError, TypeError):
      least = more = 0.
    wish = max(min(least, 3.) - t_follow, 0.) if math.isfinite(least) else 0.
    wish = max(wish, min(more, .5) if math.isfinite(more) else 0.)
    self.extra += max(-EASE * self.dt, min(EASE * self.dt, wish - self.extra))
    return t_follow + max(0., self.extra)
