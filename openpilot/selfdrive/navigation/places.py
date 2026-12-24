"""Addresses, crossings and places of one country on the device, searched without a network. Built by tools/osm_navigation/build_places.py.

street    one row for every street, lane and alley of a district with its house numbers as a compressed list
place     shops, stations, sights and other named places; key holds every spelling
crossing  where two named roads meet
"""
import math
import os
from pathlib import Path
import re
import sqlite3
import struct
import unicodedata
import zlib

ROOT = Path(os.environ.get('CARROT_ROUTING_DIR', '/data/media/0/carrot/routing'))
VERSION = '1'
NUMBER = struct.Struct('<HHhh')  # house number, second number, north and east of the middle of the street in 1e-5 degrees
DIGITS = {c: str(i) for i, c in enumerate('〇一二三四五六七八九')}
CITY = re.compile(r'(?:台灣省|福建省)?([^\d縣市]{2}[縣市])')
DISTRICT = re.compile(r'([^\d路街道段巷弄號]{1,4}?[區鄉鎮市])(?!區)')  # 平鎮區 is not 平鎮
HOUSE = re.compile(r'(?:臨)?(\d+)(?:[-之](\d+))?號?(?:之(\d+))?$')
CROSS = re.compile(r'(?:與|和|跟|及|/|&|、)')


# ---- one spelling for everything ----

def chinese_number(text):
  """二十一 is 21. Only used in front of 段."""
  if '十' in text:
    tens, _, ones = text.partition('十')
    return str((int(DIGITS.get(tens, '1')) if tens else 1) * 10 + (int(DIGITS[ones]) if ones in DIGITS else 0))
  return ''.join(DIGITS.get(c, c) for c in text)


def normal(text):
  text = unicodedata.normalize('NFKC', text or '').lower().replace('臺', '台').replace('郷', '鄉').replace('号', '號').replace('区', '區').replace('县', '縣')
  text = re.sub(r'[\s,.()\[\]·・\'"「」『』、:;!?_]+', '', text)
  return re.sub(r'([〇一二三四五六七八九十]+)(?=段)', lambda m: chinese_number(m[1]), text)


def pack(numbers, lat, lon):
  """numbers: {(house number, second number): (latitude, longitude)}"""
  rows = []
  for (first, second), (y, x) in sorted(numbers.items()):
    north, east = round((y - lat) * 1e5), round((x - lon) * 1e5)
    if first < 65536 and second < 65536 and abs(north) < 32768 and abs(east) < 32768:
      rows.append(NUMBER.pack(first, second, north, east))
  return zlib.compress(b''.join(rows), 9)


def unpack(blob, lat, lon):
  return {(first, second): (lat + north * 1e-5, lon + east * 1e-5) for first, second, north, east in NUMBER.iter_unpack(zlib.decompress(blob))}


def split_address(text):
  """(city, district, street, (number, second number) or None) of an address in one spelling. Village, floor and room are left out."""
  text = re.sub(r'^\d{3,6}(?=\D)', '', normal(text))
  text = re.sub(r'號(?!之\d).*$', '號', text)
  text = re.sub(r'(號之\d+)\D.*$', r'\1', text)
  city = district = ''
  if match := CITY.match(text):
    city, text = match[1], text[match.end():]
  if match := DISTRICT.match(text):
    if len(match[1]) > 1 and match.end() < len(text):
      district, text = match[1], text[match.end():]
  text = re.sub(r'^[^\d路街道段巷弄號]{1,4}[里村](?=(?:\d+鄰)?.*[路街道段巷弄])(?:\d+鄰)?', '', text)
  text = re.sub(r'^(?:\D{1,5}[里村])?\d+鄰', '', text)
  number = None
  if (match := HOUSE.search(text)) and match.start() and (text.endswith('號') or '號之' in text or text[match.start() - 1] in '路街道段巷弄'):
    number, text = (int(match[1]), int(match[2] or match[3] or 0)), text[:match.start()]
  return city, district, text, number


# ---- searching ----

def metres(a, b, c, d):
  return math.hypot((a - c) * 111195, (b - d) * 111195 * math.cos(math.radians(a)))


def house(numbers, wanted):
  """The very number, or the nearest on the same side of the street, or None."""
  if wanted in numbers:
    return wanted
  if (wanted[0], 0) in numbers:
    return wanted[0], 0
  near = min(numbers, key=lambda n: (n[0] % 2 != wanted[0] % 2, abs(n[0] - wanted[0]), n[1]), default=None)
  return near if near is not None and abs(near[0] - wanted[0]) <= 20 else None


class Places:
  def __init__(self, path):
    self.db = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True, check_same_thread=False)
    self.db.execute('PRAGMA cache_size=-4000')
    if dict(self.db.execute('SELECT key, value FROM meta')).get('version') != VERSION:
      raise ValueError('another version')

  def close(self):
    self.db.close()

  def search(self, query, near=None, limit=5):
    """The best matches. An exact address stands alone unless other towns have the same one."""
    text = normal(query)
    if len(text) < 2:
      return []
    city, district, street, number = split_address(query)
    unit = '號之' in text  # 5號之1 is a flat in number 5
    found = self.addresses(city, district, street, number, unit) if street else []
    if number and not found and (village := re.match(r'\D{1,4}?[里村](?=\D)', street)):
      found = self.addresses(city, district, street[village.end():], number, unit)
    exact = [r for r in found if r['match_confidence'] == 'exact']
    if number and exact:
      return self.best(exact, near, limit)
    if not number:
      found += self.crossings(query, city, district)
      found += self.named(query)
    return self.best(found, near, limit)

  def best(self, found, near, limit):
    """Better matches first, among equal ones the more important and the closer."""
    def order(row):
      away = metres(*near, row['latitude'], row['longitude']) / 1000 if near else 0.
      return row['_tier'] + math.log1p(away) * .8 - row['_rank']
    result = []
    for row in sorted(found, key=order):
      if all(normal(row['place_name']) != normal(other['place_name']) or metres(row['latitude'], row['longitude'], other['latitude'], other['longitude']) > 500 for other in result):
        result.append(row)
      if len(result) == limit:
        break
    return [{k: v for k, v in row.items() if k[0] != '_'} | ({'distance_m': round(metres(*near, row['latitude'], row['longitude']))} if near else {}) for row in result]

  @staticmethod
  def row(lat, lon, name, kind, tier, rank=0., exact=True):
    return {'latitude': round(lat, 6), 'longitude': round(lon, 6), 'place_name': name, 'feature_type': kind, 'accuracy': 'rooftop' if kind == 'address' and exact else 'approximate' if not exact else 'point',
            'match_confidence': 'exact' if exact else 'medium', '_tier': tier, '_rank': rank}

  @staticmethod
  def inside(area, city, district):
    area = normal(area)
    return area.startswith(city) and district in area[len(city):]

  def addresses(self, city, district, street, number, unit=False):
    result = []
    for area, name, lat, lon, blob in self.db.execute('SELECT area, name, lat, lon, numbers FROM street WHERE key = ?', (street,)):
      if not self.inside(area, city, district):
        continue
      if number is None:
        result.append(self.row(lat, lon, area + name, 'street', 1.))
        continue
      numbers = unpack(blob, lat, lon)
      if there := house(numbers, number):
        # Named by the house it is, not by the one asked for
        exact = there == number or unit and there == (number[0], 0)
        label = f'{area}{name}{there[0]}{"之" + str(there[1]) if there[1] else ""}號'
        result.append(self.row(*numbers[there], label, 'address', 0. if exact else 3., exact=exact))
    return result

  def crossings(self, query, city, district):
    parts = [normal(p) for p in CROSS.split(unicodedata.normalize('NFKC', query)) if p.strip()]
    if len(parts) == 1:
      # 忠孝東路敦化南路口
      parts = re.findall(r'[^\d路街道]+(?:路|街|大道)(?:\d+段)?', split_address(re.sub(r'(交叉)?口$', '', normal(query)))[2])
    if len(parts) != 2:
      return []
    first = split_address(parts[0])[2]
    second = re.sub(r'(交叉)?(路)?口$', lambda m: '路' if m[2] else '', parts[1])
    result = []
    for a, b in ((first, second), (second, first)):
      for area, one, two, lat, lon in self.db.execute('SELECT area, a, b, lat, lon FROM crossing WHERE akey >= ? AND akey < ? AND bkey LIKE ? LIMIT 100',
                                                       (a, a + '\U0010ffff', b + '%')):
        if self.inside(area, city, district):
          result.append(self.row(lat, lon, f'{area}{one}、{two}口', 'intersection', 0.))
    return result

  def named(self, query):
    terms = [t for t in map(normal, query.split()) if t]
    text = normal(query)
    result = []
    for term in sorted(terms, key=len, reverse=True):
      if len(term) > 1 and not result:
        result = self.containing(term, terms, text)
    if not result and len(terms) == 1:
      # 左營高鐵站, 內湖好市多: two parts in another order
      whole = re.sub(r'(?<=..)車?站$', '', text)
      for cut in range(2, min(len(whole) - 1, 9)):
        parts = [whole[:cut], whole[cut:]]
        result += self.containing(max(parts, key=len), parts, text)
    # A name of its own wins over a closer one that only begins like it. A chain has many shops of the same name.
    own = [r for r in result if r['match_confidence'] == 'exact']
    if len({(round(r['latitude'], 1), round(r['longitude'], 1)) for r in own}) <= 3:
      for row in own:
        row['_tier'] -= 4.
    return result

  def containing(self, longest, terms, text):
    rows = self.db.execute('SELECT DISTINCT p.name, p.area, p.lat, p.lon, p.rank, k.key FROM placekey k JOIN place p ON p.id = k.id WHERE instr(k.key, ?) LIMIT 4000',
                           (longest,)).fetchall()
    result = []
    for name, area, lat, lon, rank, key in rows:
      whole = key + normal(area)
      if all(t in whole for t in terms):
        tier = 0. if key == text or key == longest and len(terms) > 1 else 1.2 if key.startswith(longest) else 2.4
        result.append(self.row(lat, lon, f'{name}，{area}' if area else name, 'poi', tier, rank, exact=key == text))
    return result


def installed(root=ROOT):
  """The search file on the device, or None."""
  try:
    return next(iter(sorted(root.glob('*.places'))), None)
  except OSError:
    return None
