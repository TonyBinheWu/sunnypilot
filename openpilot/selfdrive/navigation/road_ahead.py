"""Bends of the road the car is on, from the map on the device. Needs no route.

Where the map leaves it open which road the car is on, or where it goes on, the known part ends there.
"""
import json
import math
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation.scene_world import CIRCUMFERENCE, TILES, tile_position

AHEAD = 600.0              # m
PASSED = 10.0              # m behind the car a corner still counts
SPAN, MOTORWAY_SPAN = 40.0, 120.0  # m of road at least that the angle of a bend is taken over
CLEAN = 20.0               # m, the direction of shorter pieces is mostly rounding
SIMPLIFIED = 3.0           # m a drawn road may be beside the real one
MATCH, MATCH_ANGLE = 18.0, math.radians(35)
CLEAR = 6.0                # m another road has to be farther away
SAME = 1.5                 # m, pieces of one road meet or lie on each other
KEEP = 4.0                 # m to the road followed before
TURN = math.radians(60)    # a sharper continuation is a turn into another road
FORK = math.radians(15)
LATERAL_ACCEL = 2.0        # m/s², as in sunnypilot's map data
DECEL, MARGIN = .8, 1.0    # m/s², s before the bend at which its speed is reached
MIN_SPEED = 20 / 3.6
MAX_AGE = 3.0              # s
FILE = Path('/dev/shm/carrot_road_ahead.json')


def between(a, b):
  return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


class Pieces:
  """All road pieces around the car in metres north and east of it, once per direction that may be driven."""
  def __init__(self, tiles, lat, lon):
    metres = CIRCUMFERENCE * math.cos(math.radians(lat)) / TILES
    centre, reach = np.array(tile_position(lat, lon)), (AHEAD + 100) / metres
    a, b, self.ways, self.bridges, count = [], [], [], [], 0
    for tile in tiles:
      for line, low, high, kind, link, forward, backward, *bridge in tile.ways:
        if (low > centre + reach).any() or (high < centre - reach).any():
          continue
        points = (line - centre) * metres
        points = np.column_stack((-points[:, 1], points[:, 0]))
        for allowed, row in ((forward, points), (backward, points[::-1])):
          if allowed:
            a.append(row[:-1])
            b.append(row[1:])
            self.ways.append((row, kind, link, count))
            self.bridges.append(any(bridge))
            count += len(row) - 1
    self.a = np.concatenate(a) if a else np.empty((0, 2))
    self.b = np.concatenate(b) if b else np.empty((0, 2))
    self.way = np.repeat(np.arange(len(a)), [len(row) for row in a]) if a else np.empty(0, int)
    d = self.b - self.a
    self.length2 = np.maximum((d ** 2).sum(axis=1), 1e-9)
    self.heading = np.arctan2(d[:, 1], d[:, 0])

  def near(self, point, heading, reach, angle):
    """The nearest place of every way: (distance, turn, way, segment, place), nearest first."""
    if not len(self.a):
      return []
    d = self.b - self.a
    t = np.clip(((point - self.a) * d).sum(axis=1) / self.length2, 0, 1)
    place = self.a + t[:, None] * d
    distance = np.hypot(*(place - point).T)
    turn = np.abs((self.heading - heading + np.pi) % (2 * np.pi) - np.pi)
    best = {}
    for i in np.flatnonzero((distance <= reach) & (turn <= angle)):
      row = (float(distance[i]), float(turn[i]), int(self.way[i]), int(i), place[i])
      # At a corner both segments are equally near: the later one goes on
      if self.way[i] not in best or row[0] <= best[self.way[i]][0] + 1e-6:
        best[self.way[i]] = row
    return sorted(best.values(), key=lambda row: row[:2])

  def rest(self, way, segment):
    points, _, _, first = self.ways[way]
    return points[segment - first + 1:]


def end_heading(path):
  """Direction over the last metres, a single short piece says little."""
  last, i = path[-1], len(path) - 2
  while i > 0 and np.hypot(*(last - path[i])) < 8:
    i -= 1
  return math.atan2(*(last - path[i])[::-1])


def match(pieces, heading, before):
  found = pieces.near(np.zeros(2), heading, MATCH, MATCH_ANGLE)
  if not found:
    return None
  if before is not None and len(before) > 1:
    for row in found:
      d = np.diff(before, axis=0)
      t = np.clip(((row[4] - before[:-1]) * d).sum(axis=1) / np.maximum((d ** 2).sum(axis=1), 1e-9), 0, 1)
      if np.hypot(*(before[:-1] + t[:, None] * d - row[4]).T).min() < KEEP:
        return row
  first = found[0]
  for other in found[1:]:
    apart = float(np.hypot(*(other[4] - first[4])))
    if apart > SAME and other[0] - first[0] < CLEAR:
      return None  # beside or below another road
  return first


def follow(pieces, start, used=None, starts=None):
  """The road from the car on, until it ends or forks. used: gets the ways it takes, starts: (way, m until it begins)."""
  _, _, way, segment, place = start
  path, length, used = [place], 0.0, set() if used is None else used
  used.add(way)
  starts = [] if starts is None else starts
  while True:
    for point in pieces.rest(way, segment):
      step = float(np.hypot(*(point - path[-1])))
      if step > .01:
        path.append(point)
        length += step
    if length >= AHEAD or len(path) < 2:
      return np.array(path)
    heading, kind, link = end_heading(path), pieces.ways[way][1], pieces.ways[way][2]
    choices = []
    for row in pieces.near(path[-1], heading, SAME, TURN):
      if row[2] in used or not len(rest := pieces.rest(row[2], row[3])) or np.hypot(*(rest[-1] - path[-1])) < SAME:
        continue
      _, other, other_link, _ = pieces.ways[row[2]]
      choices.append((row[1] + math.radians(20) * (other != kind) + math.radians(25) * (other_link and not link), row))
    if not choices:
      return np.array(path)
    choices.sort(key=lambda choice: choice[0])
    if len(choices) > 1 and choices[1][0] - choices[0][0] < FORK and between(*(pieces.heading[c[1][3]] for c in choices[:2])) > .02:
      return np.array(path)
    _, _, way, segment, _ = choices[0][1]
    used.add(way)
    starts.append((way, length))


def bends(path, least=SPAN):
  """[distance, curvature] at the corners of the path.

  The map keeps an arc as a few straight pieces, on a motorway of 100 m each. The angle of a corner belongs to half of
  both pieces beside it, so a polygon gives the radius of its arc. Short pieces are taken together, their angles are noise."""
  pieces = np.diff(path, axis=0)
  length = np.hypot(*pieces.T)
  keep = length > .5
  pieces, length = pieces[keep], length[keep]
  if len(pieces) < 2:
    return []
  heading = np.arctan2(pieces[:, 1], pieces[:, 0])
  angle = (np.diff(heading) + np.pi) % (2 * np.pi) - np.pi
  span, at = (length[:-1] + length[1:]) / 2, np.cumsum(length)[:-1]
  rows = []
  for i in range(len(angle)):
    if at[i] > AHEAD:
      break
    low, high = i, i + 1
    while (covered := span[low:high].sum()) < least and (low > 0 or high < len(angle)):
      # the nearer corner first
      if high == len(angle) or low > 0 and at[i] - at[low - 1] <= at[high] - at[i]:
        low -= 1
      else:
        high += 1
    # A single corner that is sharper than its arc could be drawn hides a tighter bend
    curvature = abs(angle[low:high].sum()) / max(covered, least)
    if min(length[i], length[i + 1]) >= CLEAN:
      curvature = max(curvature, angle[i] ** 2 / (8 * SIMPLIFIED))
    rows.append([round(float(at[i]), 1), round(float(curvature), 5)])
  return rows


class RoadAhead:
  def __init__(self, tile):
    self.tile = tile                     # (x, y, now) -> scene_world.Tile or None
    self.path = self.origin = None
    self.kinds, self.highway = set(), False  # of the ways of our road, and whether we are on a motorway
    self.road, self.bridge = None, False     # (kind, link) of the way below us, and whether it is a bridge
    self.joins = None                    # m until our ramp is a motorway or an expressway itself
    self.meets = []                      # where other roads meet ours, for courtesy.py only

  def update(self, lat, lon, heading, now, meets=False):
    x, y = tile_position(lat, lon)
    reach = AHEAD / (CIRCUMFERENCE * math.cos(math.radians(lat)) / TILES)
    # Only what lies ahead: four tiles at most
    dx, dy = math.sin(heading) * reach, -math.cos(heading) * reach
    near = 100 / AHEAD * reach
    columns = range(math.floor(min(x, x + dx) - near), math.floor(max(x, x + dx) + near) + 1)
    rows = range(math.floor(min(y, y + dy) - near), math.floor(max(y, y + dy) + near) + 1)
    tiles = [tile for i in columns for j in rows if (tile := self.tile(i, j, now)) is not None]
    pieces = Pieces(tiles, lat, lon)
    before = None
    if self.path is not None:
      metres = CIRCUMFERENCE / 360
      shift = np.array([(self.origin[0] - lat) * metres, (self.origin[1] - lon) * metres * math.cos(math.radians(lat))])
      before = self.path + shift
    start = match(pieces, heading, before)
    if start is None:
      self.path, self.origin, self.meets = None, None, []
      self.kinds, self.highway, self.road, self.bridge, self.joins = set(), False, None, False, None
      return []
    used, starts = set(), []
    self.path, self.origin = follow(pieces, start, used, starts), (lat, lon)
    self.road, self.bridge = pieces.ways[start[2]][1:3], pieces.bridges[start[2]]
    self.kinds, self.highway = {pieces.ways[way][1] for way in used}, self.road == ('motorway', False)
    self.joins = next((m for way, m in starts if pieces.ways[way][1] in ('motorway', 'trunk') and not pieces.ways[way][2]), None) if self.road[1] else None
    from openpilot.selfdrive.navigation.courtesy import junctions
    self.meets = junctions(pieces, self.path) if meets else []
    return bends(self.path, MOTORWAY_SPAN if pieces.ways[start[2]][1:3] == ('motorway', False) else SPAN)


def speed_cap(rows, driven, speed):
  """The speed in m/s that still allows a gentle slowdown for every bend ahead, or None."""
  cap = math.inf
  for distance, curvature in rows:
    if distance < driven - PASSED or curvature < 1e-4:
      continue
    bend = max(MIN_SPEED, math.sqrt(LATERAL_ACCEL / curvature))
    cap = min(cap, math.sqrt(bend ** 2 + 2 * DECEL * max(0., distance - driven - bend * MARGIN)))
  return cap if cap < max(speed, MIN_SPEED) + 15 else None


class RoadReader:
  """For the process that publishes the map curve speed. Old data is no data."""
  def __init__(self, path=FILE):
    self.path, self.stamp, self.row = path, None, None

  def cap_kph(self, speed, now):
    try:
      stamp = self.path.stat().st_mtime_ns
      if stamp != self.stamp:
        self.row, self.stamp = json.loads(self.path.read_bytes()), stamp
      age = now - self.row['time']
      if not (0 <= age <= MAX_AGE and math.isfinite(speed)):
        return 0.
      cap = speed_cap(self.row['bends'], speed * age, speed)
    except (OSError, ValueError, KeyError, TypeError):
      return 0.
    return 0. if cap is None else cap * 3.6
