"""Roads, buildings, water and green areas around the car from the map on the device, for its own 3D scene. Display only.

A tile of a city holds thousands of buildings. Streets are decoded once per tile, of a building only its first point,
and the rest when the car comes near. Nothing is downloaded here: tiles come from the installed country map or from
those the cockpit app has kept. Building heights are illustrative, the map has none.
"""
import gzip
import io
import math
import sqlite3
import time
from collections import OrderedDict
from pathlib import Path
from typing import NamedTuple

import numpy as np

from openpilot.selfdrive.navigation.shortbread import active_country, metadata, read_tile
from openpilot.selfdrive.navigation.vector_tile import decode_value, fields, integers, unzigzag

ZOOM = 14
TILES = 1 << ZOOM
CIRCUMFERENCE = 40075016.686
DEGREE = 111319.49
TILE_LIMIT = 8 * 1024 ** 2
KEEP = 30 * 86400          # s before a kept tile is requested again
RADIUS = 190.0             # m of surroundings
BUILDINGS = 150.0          # m
REBUILD = 45.0             # m driven before they are gathered again
MAX_BUILDINGS = 160
SPACING, OVERLAP, LANE, CURB = 14.0, 1.5, 3.2, 0.38
MAX_CORNERS = 160
MIN_TUNNEL = 30.0          # m, shorter ones are the underside of a bridge
LAYERS = ('water', 'green', 'curb', 'road', 'bridge_curb', 'bridge')

# lanes both ways, lanes one way, metres beside the lanes. Same as the cockpit's osm_world.js
ROADS = {
  'motorway': (4, 3, 1.8), 'trunk': (4, 2, 1.8), 'primary': (4, 2, 1.8), 'secondary': (3, 2, 1.8), 'tertiary': (2, 1, 1.8),
  'unclassified': (1.6, 1, .4), 'residential': (1.8, 1, .4), 'living_street': (1.4, 1, .4), 'busway': (2, 1, .4), 'service': (1, 1, .2),
}
GREEN = frozenset(('forest', 'wood', 'park', 'garden', 'grass', 'grassland', 'meadow', 'scrub', 'heath', 'orchard', 'village_green',
                   'recreation_ground', 'golf_course', 'cemetery', 'playground', 'farmland'))
WATER_LAYERS = ('ocean', 'water_polygons')


class World(NamedTuple):
  lat: float                 # origin of the metric north / east frame
  lon: float
  flat: dict                 # layer: (n, 4, 2) quads
  walls: np.ndarray          # (n, 6): both ends, height, number of the building
  lines: np.ndarray          # (n, 6): both ends and half width of road pieces, and 1 or -1 where one may only drive along or against them
  tunnels: np.ndarray        # (n, 7): both ends, half width, number of the tunnel, 1 / 2 when it goes on beyond its first / last piece


def tile_position(lat, lon):
  return (lon + 180) / 360 * TILES, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * TILES


def installed(maps, x, y):
  path = Path(maps) / (active_country(Path(maps)) + '.mbtiles')
  try:
    (west, south, east, north), low, high = metadata(path, path.stat().st_mtime_ns)
    lon = (x + .5) / TILES * 360 - 180
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + .5) / TILES))))
    if low <= ZOOM <= high and west <= lon <= east and south <= lat <= north:
      return read_tile(path, ZOOM, x, y)
  except (OSError, ValueError, KeyError, sqlite3.Error):
    pass
  return None


def kept(cache, x, y):
  """(gzip data, fresh)"""
  path = Path(cache) / f'{x}_{y}.gz'
  try:
    return path.read_bytes(), time.time() - path.stat().st_mtime < KEEP  # noqa: TID251 - file times are wall clock
  except OSError:
    return None, False


def half_width(kind, link, one_way):
  row = ROADS.get(kind)
  if row is None:
    return 0.0
  return (1 if link else row[1] if one_way else row[0]) * LANE / 2 + (.8 if link else row[2])


def _rings(commands):
  """Lines or rings of one MVT geometry."""
  result, line, x, y, i = [], [], 0, 0, 0
  while i < len(commands):
    kind, count = commands[i] & 7, commands[i] >> 3
    i += 1
    if kind == 7:
      continue
    if kind not in (1, 2) or i + 2 * count > len(commands):
      raise ValueError('invalid geometry')
    for _ in range(count):
      x += unzigzag(commands[i])
      y += unzigzag(commands[i + 1])
      i += 2
      if kind == 1:
        if len(line) > 1:
          result.append(np.array(line, dtype=float))
        line = []
      line.append((x, y))
  if len(line) > 1:
    result.append(np.array(line, dtype=float))
  return result


class Tile:
  """Geometry in world tile units, x east and y south."""
  def __init__(self, data, x, y):
    self.origin = np.array([x, y], dtype=float)
    self.roads, self.areas, self.buildings, self.tunnels, starts = [], [], [], [], []
    self.ways = []  # for road_ahead: line, its box, kind, link, may be driven along and against it, bridge
    for number, wire, layer in fields(data):
      if number != 3 or wire != 2:
        continue
      rows = list(fields(layer))
      name = next((v.decode() for n, w, v in rows if n == 1 and w == 2), '')
      if name not in ('streets', 'land', 'buildings', *WATER_LAYERS):
        continue
      extent = next((v for n, w, v in rows if n == 5 and w == 0), 4096)
      if extent <= 0:
        raise ValueError('invalid extent')
      if name == 'buildings':
        for n, w, feature in rows:
          geometry = next((v for fn, fw, v in fields(feature) if fn == 4 and fw == 2), b'') if n == 2 and w == 2 else b''
          first = integers(geometry[:16] + b'\0')[1:3] if len(geometry) > 12 else ()
          if len(first) == 2:
            self.buildings.append((geometry, extent))
            starts.append((unzigzag(first[0]) / extent, unzigzag(first[1]) / extent))
        continue
      keys = [v.decode() for n, w, v in rows if n == 3 and w == 2]
      values = [decode_value(v) for n, w, v in rows if n == 4 and w == 2]
      for n, w, feature in rows:
        if n == 2 and w == 2:
          self._feature(name, feature, keys, values, extent)
    self.starts = (np.array(starts) if starts else np.empty((0, 2))) + self.origin

  def _feature(self, name, feature, keys, values, extent):
    tags, geometry = [], b''
    for number, wire, value in fields(feature):
      if number == 2 and wire == 2:
        tags = integers(value)
      elif number == 4 and wire == 2:
        geometry = value
    p = {keys[a]: values[b] for a, b in zip(tags[::2], tags[1::2], strict=True)}
    kind = p.get('kind', '')
    if name == 'streets':
      half = half_width(kind, p.get('link') is True, p.get('oneway') is True or p.get('oneway_reverse') is True)
      if half and p.get('rail') is not True:
        for line in _rings(integers(geometry)):
          line = line / extent + self.origin
          if kind != 'service':
            self.ways.append((line, line.min(axis=0), line.max(axis=0), kind, p.get('link') is True,
                              p.get('oneway_reverse') is not True, p.get('oneway') is not True, p.get('bridge') is True))
          if p.get('tunnel') is True:
            self.tunnels.append((line, half, *(bool((np.abs(end - self.origin - .5) > .498).any()) for end in (line[0], line[-1]))))
            continue
          self.roads.append((line, line.min(axis=0), line.max(axis=0), half, p.get('bridge') is True,
                             1 if p.get('oneway') is True else -1 if p.get('oneway_reverse') is True else 0))
    elif name in WATER_LAYERS or kind in GREEN:
      for ring in _rings(integers(geometry)):
        if len(ring) > 2:
          ring = ring / extent + self.origin
          self.areas.append((ring, ring.min(axis=0), ring.max(axis=0), 'water' if name in WATER_LAYERS else 'green'))

  def building(self, i):
    """Its outline, holes are left out."""
    geometry, extent = self.buildings[i]
    rings = _rings(integers(geometry))
    return rings[0] / extent + self.origin if rings and len(rings[0]) > 2 else None


def area(ring):
  x, y = ring[:, 0], ring[:, 1]
  return float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))) / 2


def clip_box(ring, reach):
  for axis in (0, 1):
    for sign in (1, -1):
      inside = ring[:, axis] * sign <= reach
      if inside.all():
        continue
      if not inside.any():
        return ring[:0]
      result = []
      for i in range(len(ring)):
        a, b = ring[i - 1], ring[i]
        if inside[i - 1] != inside[i]:
          t = (reach * sign - a[axis]) / (b[axis] - a[axis])
          result.append(a + t * (b - a))
        if inside[i]:
          result.append(b)
      ring = np.array(result)
  return ring


def triangulate(ring):
  """Ear clipping. Returns quads with the last corner doubled."""
  points = [tuple(p) for p in (ring if area(ring) > 0 else ring[::-1]).tolist()]
  result = []
  while len(points) > 3:
    for i in range(len(points)):
      a, b, c = points[i - 1], points[i], points[(i + 1) % len(points)]
      cross = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
      if cross <= 1e-9:
        if cross > -1e-9:  # straight on, or doubled
          del points[i]
          break
        continue
      for p in points:
        if p in (a, b, c):
          continue
        if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]) >= 0 and
            (c[0] - b[0]) * (p[1] - b[1]) - (c[1] - b[1]) * (p[0] - b[0]) >= 0 and
            (a[0] - c[0]) * (p[1] - c[1]) - (a[1] - c[1]) * (p[0] - c[0]) >= 0):
          break
      else:
        result.append((a, b, c, c))
        del points[i]
        break
    else:
      return result  # crosses itself
  if len(points) == 3:
    result.append((*points, points[2]))
  return result


def road_strip(points):
  """Centre line with a point at least every SPACING, and the mitred normal at each."""
  points = points[np.r_[True, np.hypot(*np.diff(points, axis=0).T) > .05]]
  if len(points) < 2:
    return None
  first, last = points[0] - points[1], points[-1] - points[-2]
  points = np.vstack((points[0] + first / np.hypot(*first) * OVERLAP, points[1:-1], points[-1] + last / np.hypot(*last) * OVERLAP))
  at = np.r_[0., np.cumsum(np.hypot(*np.diff(points, axis=0).T))]
  steps = [np.linspace(a, b, max(1, math.ceil((b - a) / SPACING)), endpoint=False) for a, b in zip(at, at[1:], strict=False)]
  s = np.r_[np.concatenate(steps), at[-1]]
  centre = np.column_stack((np.interp(s, at, points[:, 0]), np.interp(s, at, points[:, 1])))
  heading = np.diff(centre, axis=0)
  heading /= np.maximum(np.hypot(heading[:, 0], heading[:, 1]), 1e-6)[:, None]
  normal = np.column_stack((-heading[:, 1], heading[:, 0]))
  joint = np.vstack((normal[:1], normal[:-1] + normal[1:], normal[-1:]))
  joint /= np.maximum(np.hypot(joint[:, 0], joint[:, 1]), 1e-3)[:, None]
  cosine = np.r_[1., np.sum(joint[1:-1] * normal[1:], axis=1), 1.]
  return centre, joint / np.maximum(cosine, .6)[:, None]


def storeys(corner, size):
  """The same building is as high from wherever it is approached."""
  seed = abs(math.sin(corner[0] * 127.1 + corner[1] * 311.7) * 43758.5453) % 1
  return 1.5 if size < 45 else 2 + int(seed * 3) if size < 400 else 2 + int(seed * 4) if size < 2500 else 2 + int(seed * 2)


def join_tunnels(pieces):
  """Pieces (points in metres, half width, open at the start, open at the end) that follow each other become one tunnel."""
  def heading(a, b):
    return (b - a) / max(float(np.hypot(*(b - a))), 1e-6)

  rest, result = list(pieces), []
  while rest:
    line, half, first, last = rest.pop(0)
    for _ in range(2):  # grow at the end, then turn it round for the other end
      grown = True
      while grown and not last:
        grown = False
        for i, (other, width, a, b) in enumerate(rest):
          for points, start, end in ((other, a, b), (other[::-1], b, a)):
            if (not start and np.hypot(*(points[0] - line[-1])) < 2
                and float(np.dot(heading(points[0], points[1]), heading(line[-2], line[-1]))) > .7):
              line, half, last, grown = np.vstack((line, points[1:])), max(half, width), end, True
              del rest[i]
              break
          if grown:
            break
      line, first, last = line[::-1], last, first
    result.append((line, half, first, last))
  return result


def build(tiles, lat, lon) -> World:
  centre, metres = np.array(tile_position(lat, lon)), CIRCUMFERENCE * math.cos(math.radians(lat)) / TILES
  reach = RADIUS / metres
  flat, lines, walls = {name: [] for name in LAYERS}, [], []

  def local(points):
    return np.column_stack((centre[1] - points[:, 1], points[:, 0] - centre[0])) * metres

  def near(low, high):
    return bool((low <= centre + reach).all() and (high >= centre - reach).all())

  for tile in tiles:
    for ring, low, high, kind in tile.areas:
      if near(low, high):
        shape = clip_box(local(ring), RADIUS)
        if 3 <= len(shape) <= MAX_CORNERS:
          flat[kind].extend(triangulate(shape))
    for line, low, high, half, bridge, way in tile.roads:
      shape = road_strip(local(line)) if near(low, high) else None
      if shape is None:
        continue
      middle, side = shape
      inside = np.hypot(middle[:, 0], middle[:, 1]) < RADIUS
      use = inside[:-1] | inside[1:]
      for name, width in (('curb', half + CURB), ('road', half)):
        l, r = middle + side * width, middle - side * width
        name = 'bridge' + ('_curb' if name == 'curb' else '') if bridge else name
        flat[name].extend(np.stack((l[:-1], r[:-1], r[1:], l[1:]), axis=1)[use])
      lines.append(np.column_stack((middle[:-1], middle[1:], np.full(len(middle) - 1, half), np.full(len(middle) - 1, way)))[use])

  tunnels = []
  for line, half, first, last in join_tunnels([(local(line), half, first, last) for tile in tiles for line, half, first, last in tile.tunnels]):
    length = float(np.hypot(*np.diff(line, axis=0).T).sum())
    if (length >= MIN_TUNNEL or first or last) and (line.min(axis=0) <= RADIUS).all() and (line.max(axis=0) >= -RADIUS).all():
      row = np.column_stack((line[:-1], line[1:]))
      tunnels.append(np.column_stack((row, np.tile((half, len(tunnels), first + 2 * last), (len(row), 1)))))

  found, seen = [], set()
  for tile in tiles:
    distance = np.hypot(*(tile.starts - centre).T) * metres
    found += [(float(distance[i]), tile, i) for i in np.flatnonzero(distance < BUILDINGS)]
  found.sort(key=lambda row: row[0])
  for _, tile, i in found[:2 * MAX_BUILDINGS]:
    ring = tile.building(i)
    if ring is None or len(ring) > MAX_CORNERS or len(seen) >= MAX_BUILDINGS:
      continue
    corner = ring.min(axis=0)
    key = tuple(np.round(corner, 6))
    shape = local(ring)
    size = area(shape)
    if key in seen or abs(size) < 12:
      continue
    seen.add(key)
    if size < 0:  # inside on the left of every wall
      shape = shape[::-1]
    after = np.roll(shape, -1, axis=0)
    long = np.hypot(*(after - shape).T) > .3
    walls.append(np.column_stack((shape, after, np.full(len(shape), 3.1 * storeys(corner, abs(size))), np.full(len(shape), len(seen))))[long])
  return World(lat, lon, {name: np.array(quads, dtype=np.float32).reshape(-1, 4, 2) for name, quads in flat.items()},
               np.concatenate(walls).astype(np.float32) if walls else np.empty((0, 6), np.float32),
               np.concatenate(lines).astype(np.float32) if lines else np.empty((0, 6), np.float32),
               np.concatenate(tunnels).astype(np.float32) if tunnels else np.empty((0, 7), np.float32))


class Surroundings:
  """The world around the car, None while the device has no map for it."""
  def __init__(self, maps):
    self.maps = Path(maps)
    self.tiles = OrderedDict()
    self.centre = None

  def _tile(self, x, y, now):
    entry = self.tiles.get((x, y))
    if entry is None or (entry[0] is None and now >= entry[1]):
      tile = None
      try:
        data = installed(self.maps, x, y) or kept(self.maps / 'scene', x, y)[0]
        if data:
          with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            raw = f.read(TILE_LIMIT + 1)
          if len(raw) <= TILE_LIMIT:
            tile = Tile(raw, x, y)
      except (OSError, EOFError, ValueError, IndexError):  # damaged: as good as none
        pass
      entry = self.tiles[x, y] = (tile, now + 30)
    self.tiles.move_to_end((x, y))
    while len(self.tiles) > 6:
      self.tiles.popitem(last=False)
    return entry[0]

  def update(self, lat, lon, now):
    """A new world, or None if the last one is still good."""
    px, py = tile_position(lat, lon)
    reach = RADIUS / (CIRCUMFERENCE * math.cos(math.radians(lat)) / TILES)
    wanted = [(x, y) for x in range(math.floor(px - reach), math.floor(px + reach) + 1) for y in range(math.floor(py - reach), math.floor(py + reach) + 1)]
    tiles = [(key, tile) for key in wanted if (tile := self._tile(*key, now)) is not None]
    keys = tuple(key for key, _ in tiles)
    if self.centre is not None and self.centre[2] == keys:
      north, east = (lat - self.centre[0]) * DEGREE, (lon - self.centre[1]) * DEGREE * math.cos(math.radians(lat))
      if math.hypot(north, east) < REBUILD:
        return None
    self.centre = lat, lon, keys
    return build([tile for _, tile in tiles], lat, lon)
