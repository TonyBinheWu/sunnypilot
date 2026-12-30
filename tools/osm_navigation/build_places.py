"""Addresses, crossings and places of a country extract as one search file for openpilot/selfdrive/navigation/places.py.

  python -m tools.osm_navigation.build_places taiwan-latest.osm.pbf taiwan.places

Needs the osmium package. Data: OpenStreetMap contributors, ODbL.
"""
import argparse
from collections import Counter, defaultdict
import os
import re
import sqlite3

from openpilot.selfdrive.navigation.places import HOUSE, VERSION, normal, pack

KINDS = ('aeroway', 'railway', 'public_transport', 'amenity', 'tourism', 'shop', 'leisure', 'healthcare', 'office', 'historic', 'man_made', 'natural', 'place', 'building')
# How much nearer a less known place has to be. In the unit of a logarithm of kilometres.
RANKS = {('aeroway', 'aerodrome'): 5., ('railway', 'station'): 4., ('amenity', 'hospital'): 2.5, ('amenity', 'university'): 2.5, ('tourism', 'attraction'): 2., ('tourism', 'museum'): 2.,
         ('shop', 'mall'): 2., ('shop', 'department_store'): 2., ('amenity', 'townhall'): 2., ('amenity', 'bus_station'): 2., ('railway', 'halt'): 2., ('place', 'city'): 3., ('place', 'town'): 2.,
         ('tourism', 'hotel'): 1., ('leisure', 'park'): 1., ('amenity', 'parking'): .5, ('amenity', 'fuel'): .5, ('amenity', 'charging_station'): .5, ('highway', 'services'): 3.}
SKIP = {('public_transport', 'platform'), ('public_transport', 'stop_position'), ('highway', 'bus_stop'), ('railway', 'switch'), ('railway', 'signal'), ('man_made', 'survey_point'),
        ('man_made', 'pipeline'), ('railway', 'rail'), ('railway', 'subway'), ('railway', 'light_rail'), ('railway', 'abandoned'), ('amenity', 'bench'), ('amenity', 'vending_machine')}
ROADS = {'motorway', 'trunk', 'primary', 'secondary', 'tertiary', 'unclassified', 'residential'}
MAIN = {'motorway', 'trunk', 'primary', 'secondary', 'tertiary'}
CELLS = (.002, .01)  # to find the district of a place by the houses around it


def kind_of(tags):
  if tags.get('highway') in ('services', 'rest_area'):
    return 'highway', 'services'
  return next(((k, tags[k]) for k in KINDS if k in tags), None)


SCOOTERS = re.compile(r'gogoro|go ?station|ionex|e-?moving|eready|kymco|睿能|光陽|光阳|機車|机车|換電|换电|電池交換|自行車|腳踏車|單車|youbike|手機', re.IGNORECASE)


def for_cars(tags):
  """Most charging stations of Taiwan in the map change the batteries of scooters."""
  if tags.get('motorcar') in ('yes', 'designated'):
    return True
  if tags.get('motorcar') == 'no' or SCOOTERS.search(' '.join(tags.get(k, '') for k in ('name', 'name:zh', 'name:en', 'brand', 'brand:en', 'operator', 'network', 'description'))):
    return False
  return not any(tags.get(k) in ('yes', 'designated') for k in ('scooter', 'motorcycle', 'moped', 'bicycle', 'small_electric_vehicle'))


def stop_of(tags):
  """(kind, name) of a place where one stops on the way, or None. Many have no name."""
  if tags.get('access') in ('private', 'no') or tags.get('disused') == 'yes':
    return None
  name = tags.get('name:zh-Hant') or tags.get('name') or tags.get('brand') or tags.get('operator') or ''
  if tags.get('amenity') == 'charging_station':
    if not for_cars(tags):
      return None
    return 'charge', name or '充電站'
  if tags.get('amenity') == 'parking' and tags.get('parking') not in ('street_side', 'lane'):
    return 'parking', name or '停車場'
  if tags.get('shop') == 'convenience' and name:
    branch = tags.get('branch', '')
    return 'shop', f'{name} {branch}' if branch and branch not in name else name
  if tags.get('amenity') == 'fuel':
    return 'fuel', name or '加油站'
  if tags.get('amenity') in ('restaurant', 'fast_food', 'food_court') and name:
    return 'food', name
  if tags.get('amenity') == 'cafe' and name:
    return 'cafe', name
  if tags.get('highway') in ('services', 'rest_area') and name and not re.search('計程車|公車|客運', name):
    return 'rest', name
  return None


def number_of(text):
  match = HOUSE.search(normal(text))
  return (int(match[1]), int(match[2] or match[3] or 0)) if match and match.start() == 0 else None


def middle(points):
  ordered = sorted(points)
  return ordered[len(ordered) // 2]


class Country:
  def __init__(self):
    self.streets = defaultdict(dict)   # (area, street) -> {(number, second): (lat, lon)}
    self.places = {}                   # (name, cell) -> (name, spellings, rank, lat, lon)
    self.stops = {}                    # (kind, cell) -> (name, lat, lon)
    self.areas = defaultdict(Counter)  # (size, cell) -> areas
    self.meeting = defaultdict(set)    # node -> road names
    self.main = set()
    self.nodes = {}

  def address(self, tags, lat, lon):
    area = (tags.get('addr:city', '') + tags.get('addr:district', '')).replace('台', '臺').replace('郷', '鄉')
    street, number = tags.get('addr:street') or tags.get('addr:place'), number_of(tags.get('addr:housenumber', ''))
    if area and street and number:
      self.streets[area, street].setdefault(number, (lat, lon))
      for size in CELLS:
        self.areas[size, round(lat / size), round(lon / size)][area] += 1

  def stop(self, tags, lat, lon):
    if found := stop_of(tags):
      kind, name = found
      # The same car park as a point and as an area is one. The longer name says more.
      key = kind, round(lat / .0004), round(lon / .0004)
      if len(name) > len(self.stops.get(key, ('',))[0]):
        self.stops[key] = name[:60], lat, lon

  def place(self, tags, lat, lon):
    kind = kind_of(tags)
    name = tags.get('name:zh-Hant') or tags.get('name')
    if not name or kind is None or kind in SKIP or len(name) > 60:
      return
    branch = tags.get('branch', '')
    if branch and branch not in name:
      name = f'{name} {branch}'
    spellings = {normal(tags[k]) for k in ('name', 'name:zh', 'name:zh-Hant', 'name:en', 'alt_name', 'short_name', 'official_name', 'old_name') if k in tags} | {normal(name)}
    if kind == ('railway', 'station') and not name.isascii():
      name = name if name.endswith('站') else name + '站'
      spellings |= {s + '站' for s in list(spellings) if not s.endswith('站') and not s.isascii()} | {s + '車站' for s in list(spellings) if not s.endswith('站') and not s.isascii()}
    key, rank = (name, round(lat / .003), round(lon / .003)), RANKS.get(kind, 0. if kind[0] != 'building' else -.5)
    if key in self.places:
      old = self.places[key]
      spellings, rank = spellings | old[1], max(rank, old[2])
      lat, lon = (lat, lon) if rank > old[2] else old[3:]
    self.places[key] = (name, spellings - {''}, rank, lat, lon)

  def area_at(self, lat, lon):
    for size in CELLS:
      y, x = round(lat / size), round(lon / size)
      for reach in range(3):
        near = Counter()
        for i in range(-reach, reach + 1):
          for j in range(-reach, reach + 1):
            near.update(self.areas.get((size, y + i, x + j), {}))
        if near:
          return near.most_common(1)[0][0]
    return ''

  def crossings(self):
    met = defaultdict(list)
    for node, names in self.meeting.items():
      if len(names) > 1 and node in self.nodes and names & self.main:
        ordered = sorted(names)
        for i, a in enumerate(ordered):
          for b in ordered[i + 1:]:
            if a in self.main or b in self.main:
              met[a, b].append(self.nodes[node])
    for (a, b), points in met.items():
      groups = defaultdict(list)
      for lat, lon in points:
        groups[self.area_at(lat, lon)].append((lat, lon))
      for area, group in groups.items():
        yield area, a, b, *middle(group)

  def write(self, path):
    if os.path.exists(path):
      os.unlink(path)
    db = sqlite3.connect(path)
    db.executescript('''PRAGMA page_size=4096; PRAGMA journal_mode=OFF;
      CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
      CREATE TABLE street(key TEXT, area TEXT, name TEXT, lat REAL, lon REAL, numbers BLOB);
      CREATE TABLE place(id INTEGER PRIMARY KEY, name TEXT, area TEXT, lat REAL, lon REAL, rank REAL);
      CREATE TABLE placekey(key TEXT, id INTEGER, PRIMARY KEY(key, id)) WITHOUT ROWID;
      CREATE TABLE stop(kind TEXT, name TEXT, area TEXT, lat REAL, lon REAL);
      CREATE TABLE crossing(akey TEXT, bkey TEXT, area TEXT, a TEXT, b TEXT, lat REAL, lon REAL);''')
    db.execute('INSERT INTO meta VALUES (?, ?)', ('version', VERSION))
    for (area, street), numbers in self.streets.items():
      lat, lon = middle(numbers.values())
      db.execute('INSERT INTO street VALUES (?,?,?,?,?,?)', (normal(street), area, street, round(lat, 6), round(lon, 6), pack(numbers, round(lat, 6), round(lon, 6))))
    for i, (name, spellings, rank, lat, lon) in enumerate(self.places.values()):
      db.execute('INSERT INTO place VALUES (?,?,?,?,?,?)', (i, name, self.area_at(lat, lon), round(lat, 6), round(lon, 6), rank))
      db.executemany('INSERT OR IGNORE INTO placekey VALUES (?,?)', ((s, i) for s in spellings))
    db.executemany('INSERT INTO crossing VALUES (?,?,?,?,?,?,?)', ((normal(a), normal(b), area, a, b, round(lat, 6), round(lon, 6)) for area, a, b, lat, lon in self.crossings()))
    db.executemany('INSERT INTO stop VALUES (?,?,?,?,?)', ((kind, name, self.area_at(lat, lon), round(lat, 6), round(lon, 6)) for (kind, *_), (name, lat, lon) in sorted(self.stops.items())))
    db.executescript('CREATE INDEX stop_kind ON stop(kind, lat); CREATE INDEX street_key ON street(key); CREATE INDEX crossing_key ON crossing(akey);')
    db.commit()
    db.execute('VACUUM')
    counts = {t: db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in ('street', 'place', 'placekey', 'crossing', 'stop')}  # noqa: S608 - fixed names
    db.close()
    return counts | {'house numbers': sum(map(len, self.streets.values()))}


def read(path):
  import osmium
  country = Country()
  for road in osmium.FileProcessor(path, osmium.osm.WAY).with_filter(osmium.filter.KeyFilter('highway')):
    name = road.tags.get('name')
    if name and road.tags['highway'] in ROADS:
      if road.tags['highway'] in MAIN:
        country.main.add(name)
      for node in road.nodes:
        country.meeting[node.ref].add(name)
  country.meeting = defaultdict(set, {node: names for node, names in country.meeting.items() if len(names) > 1})
  for o in osmium.FileProcessor(path).with_locations().with_areas():
    if o.is_node():
      if o.id in country.meeting:
        country.nodes[o.id] = o.location.lat, o.location.lon
      if not o.tags:
        continue
      lat, lon = o.location.lat, o.location.lon
    elif o.is_area():
      if 'name' not in o.tags and 'addr:housenumber' not in o.tags and o.tags.get('amenity') not in ('parking', 'charging_station', 'fuel'):
        continue
      points = [(n.lat, n.lon) for ring in o.outer_rings() for n in ring if n.location.valid()]
      if not points:
        continue
      lat, lon = (sum(v) / len(points) for v in zip(*points, strict=True))
    else:
      continue
    tags = dict(o.tags)
    if 'addr:housenumber' in tags:
      country.address(tags, lat, lon)
    if 'name' in tags:
      country.place(tags, lat, lon)
    country.stop(tags, lat, lon)
  return country


if __name__ == '__main__':
  cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  cli.add_argument('source')
  cli.add_argument('target')
  args = cli.parse_args()
  print(read(args.source).write(args.target))
