"""What the map knows about our road: the next exit, bridges, speed limit, cameras, level crossings, unpaved stretches, zebra crossings.
And places around for the map. From OpenStreetMap, display only and incomplete.

The data comes with the software (assets/navigation/taiwan_facts.npz, built by tools/osm_navigation/build_facts.py).
"""
import json
import math
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation.road_signals import ANY, AWAY, KINDS, METRES

DATA = Path(__file__).resolve().parents[1] / 'assets/navigation/taiwan_facts.npz'
LANES = DATA.with_name('taiwan_lanes.npz')  # built by tools/osm_navigation/build_lanes.py
FILE = Path('/dev/shm/carrot_facts_ahead.json')
EXIT, BRIDGE, LIMIT = range(3)
CAMERA, RAIL, ROUGH, ZEBRA = range(4)
POINTS = ('camera', 'rail', 'rough', 'zebra')
PLACES = ('subway', 'train', 'airport', 'school', 'hospital')
SEEN = (500., 300., 300., 150.)      # m that each of POINTS is told before
BESIDE = (22., 8., 8., 8.)           # m from the line of our road
SAME = (60., 45., 60., 12.)          # m between those that are one
LINE_BESIDE, LINE_ANGLE = 12., math.radians(25)
BEYOND = 3.                          # m before the start of a line or after its end
STEP, BRIDGE_AHEAD = 10., 150.       # m


class Lines:
  """Stretches of road in the direction of travel, each with a number."""
  def load(self, d):
    size = d['line_size'].astype(int)
    points = np.column_stack((np.cumsum(d['line_lat']), np.cumsum(d['line_lon']))) * 1e-5
    line = np.repeat(np.arange(len(size)), size)
    joined = np.flatnonzero(line[1:] == line[:-1])
    a, b = points[joined], points[joined + 1]
    step = np.hypot((b[:, 0] - a[:, 0]) * METRES, (b[:, 1] - a[:, 1]) * METRES * np.cos(np.radians(a[:, 0])))
    line = line[joined]
    run = np.cumsum(step)
    last = np.append(np.flatnonzero(np.diff(line)), len(line) - 1)
    left = run[last][line] - run + step  # from the start of the piece to the end of its line
    order = np.argsort(np.minimum(a[:, 0], b[:, 0]), kind='stable')
    self.a, self.b, self.line, self.left = a[order], b[order], line[order], left[order]
    self.low = np.minimum(self.a[:, 0], self.b[:, 0])
    self.tall = float(np.abs(self.a[:, 0] - self.b[:, 0]).max())
    self.what, self.road, self.value = d.get('line_what', np.zeros(len(size), np.uint8)), d['line_road'], d['line_value'].astype(int)

  def pieces(self, lat, lon, reach, road):
    """Pieces of lines of this kind of road around the place: metres of both ends (north, east), m to the end of the line, line."""
    i, j = np.searchsorted(self.low, (lat - reach / METRES - self.tall, lat + reach / METRES))
    scale = np.array([METRES, METRES * math.cos(math.radians(lat))])
    a, b = (self.a[i:j] - (lat, lon)) * scale, (self.b[i:j] - (lat, lon)) * scale
    line = self.line[i:j]
    near = (np.minimum(a, b) <= reach).all(axis=1) & (np.maximum(a, b) >= -reach).all(axis=1) & (self.road[line] == road)
    return a[near], b[near], self.left[i:j][near], line[near]

  def on(self, pieces, place, heading, what):
    """(m to the end, line) of the line of this sort below the place, or None."""
    a, b, left, line = pieces
    if not len(a):
      return None
    d = b - a
    length = np.maximum(np.hypot(*d.T), 1e-6)
    along = ((place - a) * d).sum(axis=1) / length
    t = np.clip(along / length, 0, 1)
    apart = np.hypot(*(a + t[:, None] * d - place).T)
    turn = np.abs((np.arctan2(d[:, 1], d[:, 0]) - heading + np.pi) % (2 * np.pi) - np.pi)
    fits = np.flatnonzero((apart <= LINE_BESIDE) & (along >= -BEYOND) & (along <= length + BEYOND) & (turn <= LINE_ANGLE) & (self.what[line] == what))
    if not len(fits):
      return None
    k = fits[apart[fits].argmin()]
    return float(left[k] - t[k] * length[k]), int(line[k])


MAIN = ('motorway', 'trunk', 'primary', 'secondary')


class RoadLanes(Lines):
  """How many lanes go our way. Roads with one, and those whose map entry does not tell, are not in it."""
  def __init__(self, path=LANES):
    try:
      with np.load(path) as data:
        self.load({key: data[key] for key in data.files})
      self.known = True
    except (OSError, ValueError, KeyError, IndexError):
      self.known = False

  def count(self, lat, lon, path, road):
    if not self.known or path is None or len(path) < 2 or road is None or road[0] not in KINDS:
      return None
    d = path[1] - path[0]
    found = self.on(self.pieces(lat, lon, 60., KINDS.index(road[0]) * 2 + bool(road[1])), path[0], math.atan2(d[1], d[0]), 0)
    return None if found is None else int(self.value[found[1]])


  def around(self, lat, lon, reach, most=400):
    """[lanes, one way, main road, points] of the roads around for the map. points: latitude and longitude in turn, in the direction of travel."""
    if not self.known:
      return []
    i, j = np.searchsorted(self.low, (lat - reach / METRES - self.tall, lat + reach / METRES))
    scale = np.array([METRES, METRES * math.cos(math.radians(lat))])
    a, b = (self.a[i:j] - (lat, lon)) * scale, (self.b[i:j] - (lat, lon)) * scale
    near = np.flatnonzero((np.minimum(a, b) <= reach).all(axis=1) & (np.maximum(a, b) >= -reach).all(axis=1))
    # A road for both directions is in the map twice, once per direction on the same points
    ends = {(*np.round(self.a[i + k], 5).tolist(), *np.round(self.b[i + k], 5).tolist()) for k in near}
    # Motorways last, they mostly go over the others
    near = near[np.lexsort((-self.left[i:j][near], self.line[i:j][near], -(self.road[self.line[i:j][near]] // 2).astype(int)))]
    rows, before = [], None
    for k in near:
      start, end, line = np.round(self.a[i + k], 5).tolist(), np.round(self.b[i + k], 5).tolist(), self.line[i + k]
      if before == (line, start):
        rows[-1][3] += end
      else:
        rows.append([int(self.value[line]), (*end, *start) not in ends, KINDS[self.road[line] // 2] in MAIN, start + end])
      before = (line, end)
    return rows[-most:]


class RoadFacts(Lines):
  def __init__(self, path=DATA):
    try:
      with np.load(path) as data:
        d = {key: data[key] for key in data.files}
      self.exits = json.loads(d['exits'].tobytes())
      self.load(d)
      self.lat, self.lon = np.cumsum(d['lat']) * 1e-5, d['lon'] * 1e-5
      self.points = d['what'], d['kinds'], d['course'], d['value']
      self.places = d['place_lat'] * 1e-5, d['place_lon'] * 1e-5, d['place_kind']
      self.known = True
    except (OSError, ValueError, KeyError, IndexError):  # the rest of the map works without
      self.known = False

  def ahead(self, lat, lon, path, road, kinds, bridge=False, signals=()):
    """What the screens show of our road. path: metres (north, east) from the car, road: (kind, link) below us, kinds: of its ways,
    bridge: whether the map has a bridge below us, signals: distances of traffic lights."""
    result = {'exit': None, 'bridge': None, 'limit': None, 'points': []}
    if not self.known or path is None or len(path) < 2 or road is None or road[0] not in KINDS:
      return result
    d = np.diff(path, axis=0)
    length = np.hypot(*d.T)
    start, headings = np.concatenate(([0.], np.cumsum(length))), np.arctan2(d[:, 1], d[:, 0])
    pieces = self.pieces(lat, lon, BRIDGE_AHEAD + 50, KINDS.index(road[0]) * 2 + bool(road[1]))
    if road[0] in ('motorway', 'trunk'):
      if (found := self.on(pieces, path[0], headings[0], EXIT)) is not None and found[0] > 0:
        name, lanes, reach = self.exits[self.value[found[1]]]
        result['exit'] = [round(found[0], 1), name, lanes if found[0] <= reach else '']
      if (found := self.on(pieces, path[0], headings[0], LIMIT)) is not None:
        result['limit'] = int(self.value[found[1]])
    # A road below a bridge has none of its own: at the car the map has to say that we are on it
    for distance in np.arange(0. if bridge else STEP, min(BRIDGE_AHEAD, start[-1]) + .1, STEP):
      k = min(int(np.searchsorted(start, distance, 'right')) - 1, len(d) - 1)
      place = path[k] + d[k] * min(1., (distance - start[k]) / max(length[k], 1e-6))
      if (found := self.on(pieces, place, headings[k], BRIDGE)) is not None:
        end, line = found
        whole = float(self.left[self.line == line].max())
        result['bridge'] = [round(float(distance) + end - whole, 1), round(float(distance) + end, 1), int(self.value[line])]
        break
    result['points'] = self.dots(lat, lon, path, d, length, start, headings, kinds, signals)
    return result

  def next_exit(self, lat, lon, path, road):
    """m to the next exit of our road, also when the screens do not show it."""
    if not self.known or path is None or len(path) < 2 or road is None or road[0] not in ('motorway', 'trunk'):
      return None
    d = path[1] - path[0]
    found = self.on(self.pieces(lat, lon, 60., KINDS.index(road[0]) * 2 + bool(road[1])), path[0], math.atan2(d[1], d[0]), EXIT)
    return found[0] if found is not None and found[0] > 0 else None

  def dots(self, lat, lon, path, d, length, start, headings, kinds, signals):
    reach = max(SEEN) + 50
    i, j = np.searchsorted(self.lat, (lat - reach / METRES, lat + reach / METRES))
    places = np.column_stack(((self.lat[i:j] - lat) * METRES, (self.lon[i:j] - lon) * METRES * math.cos(math.radians(lat))))
    mask = sum(1 << KINDS.index(kind) for kind in set(kinds) if kind in KINDS)
    what, on, course, value = (column[i:j] for column in self.points)
    found = []
    for k in np.flatnonzero((np.abs(places[:, 1]) <= reach) & (on & mask != 0)):
      t = np.clip(((places[k] - path[:-1]) * d).sum(axis=1) / np.maximum(length ** 2, 1e-9), 0, 1)
      apart = np.hypot(*(path[:-1] + t[:, None] * d - places[k]).T)
      n = int(apart.argmin())
      if apart[n] > BESIDE[what[k]] or t[n] == 1 and n == len(d) - 1 and apart[n] > 3:
        continue
      if course[k] != ANY and abs((math.radians(2 * int(course[k])) - headings[n] + math.pi) % (2 * math.pi) - math.pi) > AWAY:
        continue
      distance = float(start[n] + t[n] * length[n])
      if 0 < distance <= SEEN[what[k]] and not (what[k] == ZEBRA and any(abs(distance - s) < 30 for s in signals)):
        found.append((distance, int(what[k]), int(value[k])))
    result = []
    for distance, sort, limit in sorted(found):
      if not any(POINTS[sort] == row[1] and distance - row[0] < SAME[sort] for row in result):
        result.append([round(distance, 1), POINTS[sort], limit])
    return result

  def around(self, lat, lon, reach, most=24):
    """[lat, lon, kind] of places for the map, nearest first. Of the many schools only the near ones."""
    if not self.known:
      return []
    lats, lons, kind = self.places
    i, j = np.searchsorted(lats, (lat - reach / METRES, lat + reach / METRES))
    apart = np.hypot((lats[i:j] - lat) * METRES, (lons[i:j] - lon) * METRES * math.cos(math.radians(lat)))
    return [[round(float(lats[i + k]), 5), round(float(lons[i + k]), 5), PLACES[kind[i + k]]] for k in np.argsort(apart)[:most] if apart[k] <= reach]


SWITCHES = {'exit': 'vision_map_exits', 'bridge': 'vision_map_bridges', 'limit': 'vision_map_limits'}
DOT_SWITCHES = {'camera': 'vision_map_notices', 'rail': 'vision_map_notices', 'rough': 'vision_map_notices', 'zebra': 'vision_map_crossings'}
OFF = frozenset((*SWITCHES.values(), *DOT_SWITCHES.values()))


def row(time, road, facts, lat, lon, off=frozenset(), signals=(), lanes=None):
  """What the screens read. road: a RoadAhead after its update, off: switches that are turned off."""
  result = facts.ahead(lat, lon, road.path, road.road, road.kinds, road.bridge, signals)
  for key, switch in SWITCHES.items():
    if switch in off:
      result[key] = None
  result['points'] = [point for point in result['points'] if DOT_SWITCHES[point[1]] not in off]
  return {'time': time, **result, 'motorway': road.highway, 'lanes': None if lanes is None else lanes.count(lat, lon, road.path, road.road)}
