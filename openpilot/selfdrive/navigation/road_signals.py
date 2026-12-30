"""Where traffic lights stand, from OpenStreetMap. Display only: the map does not know their color, and about every sixth is missing in it.

The places come with the software (assets/navigation/taiwan_signals.npz, built by tools/osm_navigation/build_signals.py).
"""
import json
import math
from pathlib import Path

import numpy as np

DATA = Path(__file__).resolve().parents[1] / 'assets/navigation/taiwan_signals.npz'
FILE = Path('/dev/shm/carrot_signals_ahead.json')
KINDS = ('motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified', 'residential', 'living_street')
ANY = 255
METRES = 40_075_016.686 / 360  # of one degree
AHEAD = 300.                   # m that are looked at, the screen shows less
BESIDE = 8.                    # m from the line of our road
SAME = 45.                     # m between lights that belong to one crossing
AWAY = math.radians(80)        # a light for other traffic


def switched_off(path):
  """Names of what was turned off in the web settings, everything of the map is on unless it was."""
  try:
    return {key for key, value in json.loads(Path(path).read_bytes()).items() if value is False}
  except (OSError, ValueError, AttributeError):
    return set()


def wants_signals(path):
  return 'vision_map_signals' not in switched_off(path)


class RoadSignals:
  def __init__(self, path=DATA):
    try:
      with np.load(path) as data:
        self.lat, self.lon = np.cumsum(data['lat']) * 1e-5, data['lon'] * 1e-5
        self.kinds, self.course = data['kinds'], data['course']
    except (OSError, ValueError, KeyError):  # the rest of the map works without
      self.lat = self.lon = np.empty(0)
      self.kinds = self.course = np.empty(0, np.uint8)

  def near(self, lat, lon, reach):
    """Indices and metres (north, east) of what lies in a box around the place."""
    a, b = np.searchsorted(self.lat, (lat - reach / METRES, lat + reach / METRES))
    north, east = (self.lat[a:b] - lat) * METRES, (self.lon[a:b] - lon) * METRES * math.cos(math.radians(lat))
    inside = np.abs(east) <= reach
    return np.flatnonzero(inside) + a, np.column_stack((north, east))[inside]

  def ahead(self, lat, lon, path, kinds):
    """Distances along our own road to its lights, one for each crossing. path: metres (north, east) from the car, kinds: of its ways.

    A light belongs to the road it stands on. So one below an elevated road, or beside us in a parallel street, is none of ours."""
    if path is None or len(path) < 2:
      return []
    index, places = self.near(lat, lon, AHEAD + 50)
    mask = sum(1 << KINDS.index(kind) for kind in set(kinds) if kind in KINDS)
    d = np.diff(path, axis=0)
    length = np.hypot(*d.T)
    start, heading = np.concatenate(([0.], np.cumsum(length)))[:-1], np.arctan2(d[:, 1], d[:, 0])
    found = []
    for i, place in zip(index, places, strict=True):
      if not int(self.kinds[i]) & mask:
        continue
      t = np.clip(((place - path[:-1]) * d).sum(axis=1) / np.maximum(length ** 2, 1e-9), 0, 1)
      apart = np.hypot(*(path[:-1] + t[:, None] * d - place).T)
      k = int(apart.argmin())
      if apart[k] > BESIDE:
        continue
      if self.course[i] != ANY and abs((math.radians(2 * int(self.course[i])) - heading[k] + math.pi) % (2 * math.pi) - math.pi) > AWAY:
        continue
      distance = float(start[k] + t[k] * length[k])
      if 0 < distance <= AHEAD:
        found.append(distance)
    crossings = []
    for distance in sorted(found):
      if not crossings or distance - crossings[-1][0] > SAME:
        crossings.append([distance, distance])
      crossings[-1][1] = distance
    # In the middle of a crossing stand those of both roads. We stop before the first one.
    return [round(first, 1) for first, _ in crossings]

  def around(self, lat, lon, reach, most=80):
    """[lat, lon] of the crossings with lights, nearest first, for the map."""
    index, places = self.near(lat, lon, reach)
    result, taken = [], np.zeros(len(index), bool)
    for i in np.argsort(np.hypot(*places.T)) if len(index) else ():
      if taken[i]:
        continue
      same = ~taken & (np.hypot(*(places - places[i]).T) <= SAME)
      taken |= same
      result.append([round(float(self.lat[index[same]].mean()), 6), round(float(self.lon[index[same]].mean()), 6)])
      if len(result) == most:
        break
    return result


def row(time, road, signals, lat, lon):
  """What the screens read. road: a RoadAhead after its update."""
  return {'time': time, 'highway': road.highway, 'signals': signals.ahead(lat, lon, road.path, road.kinds), 'known': road.path is not None}


class SignalReader:
  """The next light on our road as (metres now, on a motorway without any), old data is no data."""
  AGE = 3.

  def __init__(self, path=FILE):
    self.path, self.stamp, self.row, self.due = path, None, None, 0.

  def read(self, now, speed):
    try:
      if now >= self.due or now < self.due - 1.:
        self.due = now + .3
        stamp = self.path.stat().st_mtime_ns
        if stamp != self.stamp:
          self.row, self.stamp = json.loads(self.path.read_bytes()), stamp
      age = now - self.row['time']
      if not (0 <= age <= self.AGE and math.isfinite(speed)):
        return None, False
      driven = speed * age
      return next((d - driven for d in self.row['signals'] if d - driven > 0), None), self.row['highway'] is True and not self.row['signals']
    except (OSError, ValueError, KeyError, TypeError):
      self.row = None if not isinstance(self.row, dict) else self.row
      return None, False
