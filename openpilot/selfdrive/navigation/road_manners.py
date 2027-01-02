"""How one drives in Taiwan, as far as it only means to go a little slower or to keep more room. Six switches, all off by default:

JunctionClear   traffic ahead stands and there is no room for us behind it beyond the junction: stop before it. Only at junctions with traffic lights,
                and at every level crossing.
SignalRules     stop at red, get ready to stop at yellow where that is possible gently, start again at green. See Signals.
TunnelRules     in a tunnel of more than a kilometre: more distance to the vehicle ahead, and nobody is passed (auto_lane_change.py).
MotorcycleCare  motorcycles that gathered in front of us at the light go first, beside them we start gently, and behind them there is more distance.
BusFirst        a bus that stands at its stop ahead on the right and signals to the left may leave it first (bus_signal.py).
ExitQueue       the queue for our exit is joined at its end (auto_lane_change.py), for that we come down to 80 km/h.

What comes out is a speed that is never higher than the cruise wants and a time to keep, for the planner (upstream_planner.py). Nothing here brakes
for an obstacle or takes the place of the planner's own following and stopping. The gas pedal always goes first.
"""
import json
import math
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation import bus_signal, courtesy

FILE = Path('/dev/shm/carrot-road-manners.json')
JUNCTION, TUNNEL, BIKES, QUEUE, SIGNALS, BUS = PARAMS = 'JunctionClear', 'TunnelRules', 'MotorcycleCare', 'ExitQueue', 'SignalRules', 'BusFirst'
MAX_AGE = 1.
STAND = 0.                 # m/s, the planner stands still
# ---- junctions
STOP_LINE = 6.             # m before the edge of the other road: the crossing for pedestrians and the line, and the map is some metres off
LIGHT = 25.                # m between the junction and a traffic light of the map
BRAKE, MOST_BRAKE = 1.2, 1.8  # m/s² that it is planned with, and above which we rather go on
STILL, STILL_FOR, STILL_SLOW, SLOW = 1., .3, 1.5, 4.  # m/s and s that the one ahead stands. Below SLOW longer: he may just start at a green light
GOES, FREE = 4., 1.        # m/s of the one ahead, and m of room beyond the junction, for going on
LONGEST = 90.              # s
TRACKS = 6.                # m from the middle of a level crossing to its edge
CRAWLS = 2.5               # m/s, at a level crossing the one ahead does not have to stand
# ---- traffic lights
WATCHED = 110.             # m to the line from which a colour counts
MIDDLE = 14.               # m from a light of the map to the line where the junction is not known
SIDEWAYS, ANGLE, APART = 12., .3, 45.  # m and tangent from our way, and m that camera and map may disagree: else it is for another road
SURE, GREEN_SURE = .3, .5  # s that a colour is seen before it counts
# s without a colour, then the model and the driver go on alone. Near the line the lamp is often above the picture
GONE, GONE_STANDING = 1.5, 3.
# At yellow we go on if the line is passed in time, article 231: 3 s up to 50 km/h and 4 s above it, less what it took to see it. Otherwise we stop.
YELLOW, FASTER_YELLOW, FAST, LATE = 3., 4., 53 / 3.6, .5
YELLOW_BRAKE, RED_BRAKE = 3., 3.5  # m/s² above which stopping is not tried, the driver has to see to it
REACTS = .6                # s until the car brakes as it is asked to
BEYOND, SHORT = 6., .8     # m: so far over the line we still stop, before the other road, and where we aim at before it
FLASHING = 6.              # s, no yellow light is that long: it flashes, which means to go on slowly and carefully
CAREFUL = 30 / 3.6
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

  def update(self, now, speed, driven, places, lights, lead, gas, rails=()):
    """m/s or None. places: [(from, to)] of junctions, lights, and rails: level crossings, all in metres of driven from our front bumper.
    lead: (distance, speed) or None."""
    self.passed = [p for p in self.passed if p > driven - 30.]
    tracks = [(rail - TRACKS, rail + TRACKS) for rail in rails]
    places = [*places, *tracks]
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
    stands = self.still is not None and now - self.still >= (STILL_SLOW if speed < SLOW else STILL_FOR)
    if self.at is None and not gas and lead is not None and speed < courtesy.SLOW:
      for a, b in places:
        ahead, rail = a - driven, (a, b) in tracks
        if ahead < STOP_LINE or any(abs(a - p) < 20. for p in self.passed):
          continue
        if not (lead[1] <= CRAWLS if rail else stands and any(a - LIGHT < light < b + LIGHT for light in lights)):
          continue
        found = courtesy.keep_clear((ahead, b - driven), speed, lead)
        if found is not None and speed ** 2 / (2 * max(.1, ahead - STOP_LINE)) < MOST_BRAKE and ahead < max(25., speed * 6):
          self.at, self.since = (a, b), now
          self.brake = max(BRAKE, speed ** 2 / (2 * max(.1, ahead - STOP_LINE)))
          break
    if self.at is None:
      return None
    return approach(self.at[0] - driven - STOP_LINE, self.brake)


def lamp(rows, distance):
  """'red', 'yellow' or 'green' of the lights for our way, None without one or with several colours: a green arrow beside a red light allows its
  direction, and which one it is the camera does not tell. rows: of scene_signals.visible_signals, distance: m to the light of the map."""
  colors = set()
  for row in rows:
    near, aside, color = row[0], row[1], row[4]
    if isinstance(near, str):
      ours = abs(aside if near == 'bearing' else aside - .5) < ANGLE
    else:
      ours = abs(aside) < SIDEWAYS and abs(near - distance) < APART
    if ours and color in ('red', 'yellow', 'green'):
      colors.add(color)
  return colors.pop() if len(colors) == 1 else None


class Signals:
  """Colour from the camera, place from the map, and only with both of them. Where either is missing everything is as without it: the model stops at
  red lights by itself. After the rules for signals of Taiwan, articles 206, 211 and 231: red forbids to cross the line, a green arrow beside it
  allows its direction, yellow announces red for at least three seconds, flashing yellow means slowly and carefully."""
  def __init__(self):
    self.color = self.seen = self.since = self.kept = None  # what is seen now and since when, and the colour that counts
    self.yellow = None     # since when
    self.line = None       # in metres of driven
    self.going = None      # line that we do not stop at any more
    self.stopping = None   # line that we stop at. Decided once, not again in the last metres
    self.pace = None       # m/s that we went when it was too late to stop at yellow: we do not hurry
    self.brake = BRAKE

  def _watch(self, now, color, standing):
    if color != self.color:
      self.color, self.since = color, now
    if color is not None and now - self.since >= (GREEN_SURE if color == 'green' else SURE):
      self.kept, self.seen = color, now
    elif self.seen is not None and now - self.seen > (GONE_STANDING if standing else GONE):
      self.kept = self.seen = None
    self.yellow = None if self.kept != 'yellow' else now if self.yellow is None else self.yellow
    return self.kept

  def update(self, now, speed, driven, places, lights, rows, gas):
    """(m/s or None, why)."""
    ahead = min((light for light in lights if light - driven > -5.), default=None)
    if ahead is None or ahead - driven > WATCHED + MIDDLE:
      self.line = None
      self._watch(now, None, speed < .3)
      return None, ''
    edge = min((a for a, b in places if a - LIGHT < ahead < b + LIGHT), key=lambda a: abs(a - ahead), default=None)
    self.line = ahead - MIDDLE if edge is None else edge - STOP_LINE
    color = self._watch(now, lamp(rows, ahead - driven), speed < .3)
    left = self.line - driven
    if self.going is not None and abs(self.going - self.line) > 30.:
      self.going = self.pace = None  # that one lies behind us
    if gas and color in ('red', 'yellow'):
      self.going, self.pace = self.line, None
    if color == 'yellow' and self.going is not None and self.pace is not None and left > -3.:
      return self.pace, 'signalPrepare'
    if color == 'green' or color is None or self.going is not None or left > WATCHED or left < -BEYOND:
      self.brake, self.stopping = BRAKE, None
      return None, ''
    if color == 'yellow' and now - self.yellow > FLASHING:
      self.stopping = None
      return CAREFUL, 'signalPrepare'
    if self.stopping is None or abs(self.stopping - self.line) > 15.:
      needed = speed ** 2 / (2 * max(.1, left - REACTS * speed)) if speed > 2. else 0.
      intime = color == 'yellow' and left < speed * ((FASTER_YELLOW if speed > FAST else YELLOW) - LATE)
      if intime or needed > (YELLOW_BRAKE if color == 'yellow' else RED_BRAKE):
        self.going = self.line
        self.pace = speed if color == 'yellow' else None
        return (None, '') if self.pace is None else (self.pace, 'signalPrepare')
      self.brake = max(BRAKE, needed)
    self.stopping = self.line
    return approach(left - SHORT, self.brake), 'signalPrepare' if color == 'yellow' else 'signalHold'


def approach(left, brake):
  """m/s with which a place left metres ahead is reached standing."""
  return min(math.sqrt(2 * brake * left), .25 + .7 * left) if left > .15 else STAND  # the last metres gently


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
    self.front = self.beside = self.ahead = self.left = self.right = None  # since when
    self.until = {}
    self.sides = [False, False]  # for controls/lib/give_way.py, which then keeps to the middle of the lane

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
    self.sides = [self._held(name, any(AROUND[0] < d < AROUND[1] and .8 < side * y < AROUND[2] for d, y in bikes), now)
                  for name, side in (('left', -1), ('right', 1))]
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
    self.signals, self.buses = Signals(), bus_signal.Buses()
    self.tell, self.told = tell or write, False
    self.tunnel = False    # for auto_lane_change.py
    self.value = None

  def read(self, now):
    """Before the map is asked. Returns whether anything is switched on."""
    if now - self.read_at >= 1.:
      self.read_at, self.on = now, {name: self.params.get_bool(name) for name in PARAMS}
    return any(self.on.values())

  def update(self, now, car, lead, places, lights, driven, objects, found_tunnel, queue, rails=(), rows=(), buses=(None, ()),
             picture=lambda place: None):
    """car: carState or None, queue: whether the queue of our exit is beside us and has no room yet, rails: as lights, level crossings,
    rows: lamps that the camera sees, buses: of bus_signal.read(), picture: bus_signal.Eye."""
    caps, more, least, sides = [], 0., 0., [False, False]
    self.tunnel = self.tunnels.update(now, found_tunnel, driven) and self.on[TUNNEL]
    if car is not None and car.canValid and str(car.gearShifter) == 'drive':
      speed, gas = max(0., float(car.vEgo)), bool(car.gasPressed)
      if self.on[JUNCTION] and (cap := self.junctions.update(now, speed, driven, places, lights, lead, gas, rails)) is not None:
        caps.append((cap, 'junctionClear'))
      if self.on[SIGNALS]:
        cap, name = self.signals.update(now, speed, driven, places, lights, rows, gas)
        if cap is not None:
          caps.append((cap, name))
      if self.on[BIKES]:
        cap, more = self.bikes.update(now, speed, objects, gas)
        sides = self.bikes.sides
        if cap is not None:
          caps.append((cap, 'motorcycles'))
      if self.on[BUS]:
        stamp, seen = buses
        self.buses.see(stamp, seen, 0. if stamp is None else driven - speed * (now - stamp))
        if (cap := self.buses.update(now, speed, driven, gas, picture)) is not None:
          caps.append((cap, 'busLeaves'))
      if self.on[QUEUE] and queue and not gas and speed > QUEUE_SPEED - 3.:
        caps.append((QUEUE_SPEED, 'exitQueue'))
      least = TUNNEL_TIME if self.tunnel else 0.
    cap, why = min(caps, default=(None, ''))
    self.value = {'time': now, 'cap': None if cap is None else round(cap, 2), 'why': why, 'least': least, 'more': more, 'bikes': sides}
    if cap is not None or least or more or any(sides) or self.told:
      self.tell(self.value)
      self.told = bool(cap is not None or least or more or any(sides))  # once more when it is over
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
