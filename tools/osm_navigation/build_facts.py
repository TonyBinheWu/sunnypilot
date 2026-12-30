#!/usr/bin/env python3
"""Packs what OpenStreetMap knows about the roads of a country besides their shape. Display only.

Usage: python tools/osm_navigation/build_facts.py taiwan-latest.osm.pbf openpilot/selfdrive/assets/navigation/taiwan_facts.npz
Lines run in the direction of travel: the last 2 km before an exit, bridges of 100 m and more, and stretches with one speed limit on
motorways and expressways. Points lie on a road: speed cameras, level crossings, the start of unpaved stretches, zebra crossings without
lights. Places are for the map: stations, airports, schools, hospitals. Data (c) OpenStreetMap contributors, ODbL.
"""
from collections import defaultdict
import json
import math
from pathlib import Path
import re
import sys

import numpy as np
import osmium

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from openpilot.selfdrive.navigation.road_facts import BRIDGE, CAMERA, EXIT, LIMIT, PLACES, RAIL, ROUGH, ZEBRA  # noqa: E402
from openpilot.selfdrive.navigation.road_signals import ANY, KINDS, METRES  # noqa: E402

FAST = ('motorway', 'trunk')
UNPAVED = ('unpaved', 'gravel', 'fine_gravel', 'ground', 'dirt', 'earth', 'mud', 'sand', 'compacted', 'pebblestone')
APPROACH, SHORT_BRIDGE = 2000., 100.  # m
FASTEST = 110                         # km/h, a higher limit is a mistake in the map
STRAIGHT = math.radians(35)
SIMPLE = 1.5                          # m a point of a line may be off


def metres(a, b):
  return (b[0] - a[0]) * METRES, (b[1] - a[1]) * METRES * math.cos(math.radians(a[0]))


def length(points):
  return sum(math.hypot(*metres(a, b)) for a, b in zip(points, points[1:], strict=False))


def heading(a, b):
  north, east = metres(a, b)
  return math.atan2(east, north)


def turn(a, b):
  return abs((b - a + math.pi) % (2 * math.pi) - math.pi)


def simple(points):
  """Douglas and Peucker."""
  keep, stack = {0, len(points) - 1}, [(0, len(points) - 1)]
  while stack:
    a, b = stack.pop()
    if b - a < 2:
      continue
    row = np.array([metres(points[a], p) for p in points[a:b + 1]])
    end = row[-1]
    t = np.clip(row @ end / max(end @ end, 1e-9), 0, 1)
    off = np.hypot(*(row - t[:, None] * end).T)
    i = int(off.argmax())
    if off[i] > SIMPLE:
      keep.add(a + i)
      stack += [(a, a + i), (a + i, b)]
  return [points[i] for i in sorted(keep)]


class Way:
  def __init__(self, item, kind, link):
    t = item.tags
    self.refs, self.points = zip(*((n.ref, (n.lat, n.lon)) for n in item.nodes if n.location.valid()), strict=True)
    self.kind, self.link, self.oneway = kind, link, t.get('oneway') in ('yes', '1', 'true') or kind == 'motorway' or t.get('junction') == 'roundabout'
    if t.get('oneway') == '-1':
      self.refs, self.points, self.oneway = self.refs[::-1], self.points[::-1], True
    self.bridge, self.lanes = t.get('bridge') not in (None, 'no'), t.get('turn:lanes') or t.get('turn:lanes:forward')
    self.viaduct = t.get('bridge') == 'viaduct' or not (t.get('bridge:name') or t.get('name') or '').endswith('橋')
    limit = re.fullmatch(r'\d{2,3}', t.get('maxspeed') or '')
    self.limit = int(limit[0]) if limit and int(limit[0]) <= FASTEST else 0
    self.name, self.destination = t.get('name'), t.get('destination') or t.get('destination:ref')
    self.unpaved = t.get('surface') in UNPAVED

  def reversed(self):
    other = object.__new__(Way)
    other.__dict__.update(self.__dict__, refs=self.refs[::-1], points=self.points[::-1], lanes=None)
    return other


def chains(ways, same):
  """Ways that follow each other in the direction of travel and are the same as one line."""
  begins = defaultdict(list)
  for way in ways:
    begins[way.refs[0]].append(way)
  used, result, followed = set(), [], set()

  def after(way):
    rows = [(turn(heading(*way.points[-2:]), heading(*w.points[:2])), id(w), w) for w in begins[way.refs[-1]] if id(w) != id(way) and same(way, w)]
    return min(rows, key=lambda r: r[:2])[2] if rows and min(rows, key=lambda r: r[:2])[0] < STRAIGHT else None
  for way in ways:
    if (n := after(way)) is not None:
      followed.add(id(n))
  for first in [w for w in ways if id(w) not in followed] + ways:  # rings have no first one
    if id(first) in used:
      continue
    row, way = [], first
    while way is not None and id(way) not in used:
      used.add(id(way))
      row.append(way)
      way = after(way)
    result.append((row, [p for i, w in enumerate(row) for p in w.points[i > 0:]]))
  return result


def exit_lanes(text, left):
  """'0010': which lanes lead out to the right, 2 to the left. None where the arrows do not tell."""
  lanes = ''.join(('2' if left else '1') if ('left' if left else 'right') in lane else '0' for lane in text.split('|'))
  return lanes if lanes.strip('0') and '0' in lanes and len(lanes) <= 7 else None


def approaches(ways, links, names):
  """(points, name, lanes, m before the exit where these begin to count)."""
  ends, inside = defaultdict(list), defaultdict(list)
  for way in ways:
    for i, ref in enumerate(way.refs):
      if i:
        (ends if i == len(way.refs) - 1 else inside)[ref].append((way, i))
  for ramp in links:
    ref = ramp.refs[0]
    if ref not in names or not (at := ends[ref] or inside[ref]):
      continue
    way, i = at[0]
    if turn(heading(*way.points[i - 1:i + 1]), heading(*ramp.points[:2])) > math.radians(70):
      continue
    ongoing = next((w.points[:2] for w in ways_from[ref]), None) or (way.points[i:i + 2] if i + 1 < len(way.points) else None)
    out = heading(ramp.points[0], ramp.points[min(3, len(ramp.points) - 1)])
    on = heading(*ongoing) if ongoing else heading(*way.points[i - 1:i + 1])
    left = (out - on + math.pi) % (2 * math.pi) - math.pi < 0
    lanes, reach, counting = way.lanes and exit_lanes(way.lanes, left), 0., True
    points, total, seen = list(way.points[:i + 1]), 0., {id(way)}
    current, part = way, length(points)
    while True:
      total += part
      counting = counting and current.lanes == way.lanes
      reach += part * counting
      if total >= APPROACH:
        break
      rows = [(turn(heading(*w.points[k - 1:k + 1]), heading(*points[:2])) + .3 * (w.name != current.name), id(w), w, k)
              for w, k in ends[current.refs[0]] + inside[current.refs[0]] if id(w) not in seen and w.kind in FAST]
      if not rows or min(rows, key=lambda r: r[:2])[0] > STRAIGHT + .3:
        break
      _, _, current, k = min(rows, key=lambda r: r[:2])
      seen.add(id(current))
      part = length(current.points[:k + 1])
      points = list(current.points[:k]) + points
    while length(points[1:]) > APPROACH and len(points) > 2:
      points.pop(0)
    name = names[ref] or ramp.destination or ''
    yield points, re.split(r'[;/(（]', name)[0].strip()[:12], lanes or '', round(min(reach, APPROACH)), way


ways_from = defaultdict(list)


def place(tags):
  if tags.get('railway') == 'station' or tags.get('station') == 'subway':
    if tags.get('railway') in ('construction', 'proposed') or tags.get('usage') == 'tourism':
      return None
    return 'subway' if tags.get('station') in ('subway', 'light_rail') or tags.get('subway') == 'yes' else 'train'
  if tags.get('aeroway') == 'aerodrome':
    return 'airport' if tags.get('iata') else None
  return {'school': 'school', 'university': 'school', 'college': 'school', 'hospital': 'hospital'}.get(tags.get('amenity'))


def main(source, target):
  ways, names, dots, places, signals = [], {}, {}, defaultdict(list), []
  wanted = osmium.filter.KeyFilter('highway', 'railway', 'aeroway', 'amenity', 'station')
  for item in osmium.FileProcessor(source).with_areas(osmium.filter.KeyFilter('railway', 'aeroway', 'amenity', 'station')).with_filter(wanted):
    t = item.tags
    if item.is_node():
      where, highway = (item.location.lat, item.location.lon), t.get('highway')
      lit = t.get('crossing') == 'traffic_signals' or t.get('crossing:signals') == 'yes'
      if highway == 'motorway_junction':
        names[item.id] = t.get('name') or ''
      elif highway == 'speed_camera':
        limit = re.fullmatch(r'\d{2,3}', t.get('maxspeed') or '')
        dots[item.id] = CAMERA, where, int(limit[0]) if limit else 0
      elif t.get('railway') == 'level_crossing':
        dots[item.id] = RAIL, where, 0
      elif highway == 'traffic_signals' or highway == 'crossing' and lit:
        signals.append(where)
      elif highway == 'crossing' and t.get('crossing') not in ('unmarked', 'no', 'informal') and t.get('crossing:markings') != 'no':
        dots[item.id] = ZEBRA, where, 0
      if name := place(t):
        places[name].append(where)
    elif item.is_way():
      kind = t.get('highway', '')
      base = kind.removesuffix('_link')
      if base in KINDS and sum(n.location.valid() for n in item.nodes) > 1:
        ways.append(Way(item, base, kind != base))
    elif item.is_area() and (name := place(t)):
      corners = [(n.lat, n.lon) for ring in item.outer_rings() for n in ring]
      places[name].append(tuple(np.mean(corners, axis=0)))
  directed = [w for way in ways for w in ((way,) if way.oneway else (way, way.reversed()))]
  main_ways, links = [w for w in directed if w.kind in FAST and not w.link], [w for w in directed if w.link]
  for way in main_ways:
    ways_from[way.refs[0]].append(way)

  lines, texts = [], ['']
  for points, name, lanes, reach, way in approaches(main_ways, links, names):
    texts.append([name, lanes, reach])
    lines.append((EXIT, way, points, len(texts) - 1))
  same_road = lambda a, b: a.kind == b.kind and a.link == b.link  # noqa: E731
  for row, points in chains([w for w in directed if w.bridge], same_road):
    if length(points) >= SHORT_BRIDGE:
      lines.append((BRIDGE, row[0], points, int(sum(w.viaduct for w in row) * 2 > len(row))))
  for row, points in chains([w for w in directed if w.limit and w.kind in FAST], lambda a, b: same_road(a, b) and a.limit == b.limit):
    lines.append((LIMIT, row[0], points, row[0].limit))
  lines = [(what, way, simple(points), value) for what, way, points, value in lines]

  for row, points in chains([w for w in directed if w.unpaved], same_road):
    if length(points) >= 50:
      dots[-len(dots) - 1] = ROUGH, points[0], 0, row[0], heading(*points[:2])
  # The road a point lies on, a camera beside it counts for the nearest one
  on, cells = defaultdict(list), defaultdict(list)
  for way in ways:
    for i, ref in enumerate(way.refs):
      if ref in dots:
        on[ref].append((way, heading(way.points[max(0, i - 1)], way.points[min(len(way.points) - 1, i + 1)])))
  lonely = {ref: dot for ref, dot in dots.items() if dot[0] == CAMERA and ref not in on}
  for way in ways:
    for a, b in zip(way.points, way.points[1:], strict=False):
      for x in range(int(min(a[0], b[0]) * 1000), int(max(a[0], b[0]) * 1000) + 1):
        for y in range(int(min(a[1], b[1]) * 1000), int(max(a[1], b[1]) * 1000) + 1):
          cells[x, y].append((way, a, b))
  for ref, dot in lonely.items():
    best = None
    for x in (-1, 0, 1):
      for y in (-1, 0, 1):
        for way, a, b in cells.get((int(dot[1][0] * 1000) + x, int(dot[1][1] * 1000) + y), ()):
          d, p = np.array(metres(a, b)), np.array(metres(a, dot[1]))
          off = float(np.hypot(*(p - np.clip(p @ d / max(d @ d, 1e-9), 0, 1) * d)))
          if off < 20 and (best is None or off < best[0]):
            best = off, way, heading(a, b)
    if best:
      on[ref].append(best[1:])
  grid = defaultdict(list)
  for lat, lon in signals:
    grid[int(lat * 1000), int(lon * 1000)].append((lat, lon))
  rows = []
  for ref, (what, where, value, *start) in dots.items():
    roads = on[ref] or ([tuple(start)] if start else [])
    if not roads:
      continue
    if what == ZEBRA and any(math.hypot(*metres(where, s)) < 35 for x in (-1, 0, 1) for y in (-1, 0, 1)
                             for s in grid.get((int(where[0] * 1000) + x, int(where[1] * 1000) + y), ())):
      continue  # the light of the crossing counts for it
    course = round(math.degrees(roads[0][1]) % 360 / 2) % 180 if start or len(roads) == 1 and roads[0][0].oneway else ANY
    rows.append((round(where[0] * 1e5), round(where[1] * 1e5), what, sum(1 << KINDS.index(k) for k in {r[0].kind for r in roads}), course, value))
  rows.sort()

  marks = []
  for kind, found in places.items():
    taken = []
    for where in found:
      if all(math.hypot(*metres(where, other)) > 250 for other in taken):
        taken.append(where)
        marks.append((round(where[0] * 1e5), round(where[1] * 1e5), PLACES.index(kind)))
  marks.sort()

  flat = np.array([p for _, _, points, _ in lines for p in points])
  flat = np.round(flat * 1e5).astype(np.int32)
  lat, lon, what, kinds, course, value = np.array(rows).T
  place_lat, place_lon, place_kind = np.array(marks).T
  Path(target).parent.mkdir(parents=True, exist_ok=True)
  np.savez_compressed(
    target, line_lat=np.diff(flat[:, 0], prepend=0).astype(np.int32), line_lon=np.diff(flat[:, 1], prepend=0).astype(np.int32),
    line_size=np.array([len(p) for _, _, p, _ in lines], np.uint16), line_what=np.array([x[0] for x in lines], np.uint8),
    line_road=np.array([KINDS.index(w.kind) * 2 + w.link for _, w, _, _ in lines], np.uint8), line_value=np.array([x[3] for x in lines], np.uint16),
    lat=np.diff(lat, prepend=0).astype(np.int32), lon=lon.astype(np.int32), what=what.astype(np.uint8), kinds=kinds.astype(np.uint8),
    course=course.astype(np.uint8), value=value.astype(np.uint8), place_lat=place_lat.astype(np.int32), place_lon=place_lon.astype(np.int32),
    place_kind=place_kind.astype(np.uint8), exits=np.frombuffer(json.dumps(texts, ensure_ascii=False, separators=(',', ':')).encode(), np.uint8))
  for name, code, column in (('exits', EXIT, [x[0] for x in lines]), ('bridges', BRIDGE, [x[0] for x in lines]), ('limits', LIMIT, [x[0] for x in lines]),
                             ('cameras', CAMERA, what), ('level crossings', RAIL, what), ('unpaved', ROUGH, what), ('zebra crossings', ZEBRA, what)):
    print(int((np.array(column) == code).sum()), name)
  print(*(f'{int((place_kind == i).sum())} {name}' for i, name in enumerate(PLACES)), len(flat), 'points of lines', Path(target).stat().st_size // 1024, 'KiB')
  print('exits with a name', sum(bool(x[0]) for x in texts[1:]), 'with lanes', sum(bool(x[1]) for x in texts[1:]))


if __name__ == '__main__':
  main(*sys.argv[1:3])
