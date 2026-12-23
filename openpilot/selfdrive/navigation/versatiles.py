"""Copy one country out of the VersaTiles planet file into a normal Shortbread package.

Download page and data: https://download.versatiles.org/ (OpenStreetMap contributors, ODbL).
Container: https://github.com/versatiles-org/versatiles-spec/blob/main/v02/readme.md
Only the indexes and tiles inside the country's boxes are requested.
"""
import asyncio
from contextlib import closing
import gzip
import math
import sqlite3
import struct
from typing import NamedTuple

import aiohttp

URL = 'https://download.versatiles.org/osm-vector/osm-vector.versatiles'
HEADERS = {'User-Agent': 'CarrotPilot-offline-map/1.0', 'Accept-Encoding': 'identity'}
# west, south, east, north. Islands far from the main one have their own box.
AREAS = {
  'taiwan': ((119.2, 21.7, 122.2, 25.4), (118.1, 24.3, 118.6, 24.6), (119.85, 25.9, 120.55, 26.45)),
  'south-korea': ((125.8, 33.0, 129.8, 38.7), (124.5, 37.6, 125.8, 38.1), (130.7, 37.4, 131.0, 37.6)),
  'andorra': ((1.4, 42.4, 1.8, 42.7),),
  'luxembourg': ((5.7, 49.4, 6.6, 50.2),),
}
GAP, SPAN = 32 * 1024, 4 * 1024**2  # merge neighbouring tiles into one request
PARALLEL, TRIES = 3, 4
MAX_INDEX = 64 * 1024**2


class Space(OSError):
  pass


class Span(NamedTuple):
  start: int
  end: int
  tiles: tuple  # (zoom, x, y, offset in the span, size)


def brotli(data):
  import brotli as codec
  try:
    value = codec.decompress(data)
  except codec.error as exc:
    raise ValueError('damaged map data') from exc
  if len(value) > MAX_INDEX:
    raise ValueError('oversized map data')
  return value


def unpack(data, compression):
  if compression == 0:
    return data
  if compression == 1:
    return gzip.decompress(data)
  if compression == 2:
    return brotli(data)
  raise ValueError('unsupported map compression')


def tile_range(area, zoom):
  west, south, east, north = area
  n = 1 << zoom
  def x(lon):
    return int((lon + 180) / 360 * n)
  def y(lat):
    return int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
  return x(west), y(north), x(east), y(south)


def read_header(data):
  if len(data) != 66 or data[:14] != b'versatiles_v02' or data[14] != 0x20 or data[15] > 2:
    raise ValueError('unexpected map container')
  return data[15], struct.unpack('>Q', data[50:58])[0], struct.unpack('>Q', data[58:66])[0]


def blocks(index, areas):
  """Blocks that touch the areas: (zoom, x0, y0, columns, blob offset, blob size, index size, wanted boxes)."""
  if len(index) % 33:
    raise ValueError('damaged map index')
  for i in range(0, len(index), 33):
    z, column, row, c0, r0, c1, r1, offset, blobs, size = struct.unpack('>BIIBBBBQQI', index[i:i + 33])
    x0, y0, x1, y1 = column * 256 + c0, row * 256 + r0, column * 256 + c1, row * 256 + r1
    wanted = []
    for area in areas:
      a = tile_range(area, z)
      box = max(x0, a[0]), max(y0, a[1]), min(x1, a[2]), min(y1, a[3])
      if box[0] <= box[2] and box[1] <= box[3]:
        wanted.append(box)
    if wanted:
      yield z, x0, y0, c1 - c0 + 1, offset, blobs, size, wanted


def spans(block, index):
  z, x0, y0, columns, base, blobs, _, wanted = block
  tiles = {(x, y) for a, b, c, d in wanted for y in range(b, d + 1) for x in range(a, c + 1)}
  found = []
  for x, y in tiles:
    offset, size = struct.unpack_from('>QI', index, 12 * ((y - y0) * columns + x - x0))
    if size:
      if offset + size > blobs:
        raise ValueError('damaged map index')
      found.append((offset, size, x, y))
  found.sort()
  start = end = None
  group = []
  for offset, size, x, y in found:
    if group and (offset - end > GAP or offset + size - start > SPAN):
      yield Span(base + start, base + end, tuple(group))
      group = []
    if not group:
      start = end = offset
    group.append((z, x, y, offset - start, size))
    end = max(end, offset + size)
  if group:
    yield Span(base + start, base + end, tuple(group))


def create(path, areas):
  db = sqlite3.connect(path, check_same_thread=False)
  db.executescript('PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;'
                   'CREATE TABLE metadata(name TEXT, value TEXT);'
                   'CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);')
  bounds = min(a[0] for a in areas), min(a[1] for a in areas), max(a[2] for a in areas), max(a[3] for a in areas)
  db.executemany('INSERT INTO metadata VALUES(?,?)', [
    ('name', 'Shortbread'), ('format', 'pbf'), ('minzoom', '0'), ('maxzoom', '14'), ('bounds', ','.join(map(str, bounds))),
    ('attribution', '© OpenStreetMap contributors'), ('source', URL)])
  return db


def store(db, span, data, compression):
  rows = []
  for z, x, y, offset, size in span.tiles:
    tile = data[offset:offset + size]
    if compression != 1:
      tile = gzip.compress(unpack(tile, compression), 5, mtime=0)
    rows.append((z, x, (1 << z) - 1 - y, tile))
  db.executemany('INSERT INTO tiles VALUES(?,?,?,?)', rows)


class Source:
  """Range requests against one unchanged version of the planet file."""
  def __init__(self, session, url=URL):
    self.session, self.url, self.version = session, url, None

  async def read(self, start, size):
    for attempt in range(TRIES):
      try:
        headers = HEADERS | {'Range': f'bytes={start}-{start + size - 1}'}
        async with self.session.get(self.url, headers=headers, timeout=aiohttp.ClientTimeout(total=300, sock_read=45)) as response:
          response.raise_for_status()
          total = response.headers.get('Content-Range', '').rpartition('/')[2]
          version = response.headers.get('ETag') or total
          if response.status != 206 or not total:
            raise ValueError('the map server does not send parts')
          if self.version is None:
            self.version = version
          elif version != self.version:
            raise ValueError('the map was replaced during the download')
          data = await response.content.readexactly(size)
        return data
      except aiohttp.ClientResponseError:
        raise
      except (aiohttp.ClientError, TimeoutError, asyncio.IncompleteReadError):
        if attempt + 1 == TRIES:
          raise
        await asyncio.sleep(2 ** attempt)


async def extract(session, country, path, progress, url=URL):
  """Write the country to path. progress(received, total) can raise Space."""
  areas, source = AREAS[country], Source(session, url)
  compression, offset, size = read_header(await source.read(0, 66))
  if not 0 < size < 16 * 1024**2:
    raise ValueError('unexpected map index')
  index = await asyncio.to_thread(brotli, await source.read(offset, size))
  work = []
  for block in blocks(index, areas):
    _, _, _, _, base, blobs, index_size, _ = block
    entries = await asyncio.to_thread(brotli, await source.read(base + blobs, index_size))
    work.extend(spans(block, entries))
  total, received = sum(s.end - s.start for s in work), 0
  progress(0, total)
  with closing(await asyncio.to_thread(create, path, areas)) as db:
    lock, queue = asyncio.Lock(), iter(work)

    async def worker():
      nonlocal received
      for span in queue:
        data = await source.read(span.start, span.end - span.start)
        async with lock:  # one writer
          await asyncio.to_thread(store, db, span, data, compression)
        received += len(data)
        progress(received, total)

    async with asyncio.TaskGroup() as group:
      for _ in range(PARALLEL):
        group.create_task(worker())

    def finish():
      db.execute('CREATE UNIQUE INDEX tile_index ON tiles(zoom_level, tile_column, tile_row)')
      db.commit()
    await asyncio.to_thread(finish)
