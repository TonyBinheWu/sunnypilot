"""Position and OpenStreetMap tiles for the cockpit's dynamic 3D scene. Display only.

Nothing here is sent to the model or to the car. Tiles come from the installed country map.
Outside of it only the tiles around the car are requested from OpenStreetMap, and kept on the
device, so a road that was driven before is also there without a connection.
https://operations.osmfoundation.org/policies/vector/
"""
import asyncio
import contextlib
import gzip
import math
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time

import aiohttp
from aiohttp import web

from openpilot.selfdrive.navigation.shortbread import active_country, metadata, read_tile
from ..config import CARROT_DATA_DIR

ZOOM = 14
TILE_URL = os.getenv('CARROT_VECTOR_TILE_URL', 'https://vector.openstreetmap.org/shortbread_v1/{z}/{x}/{y}.mvt')
HEADERS = {'User-Agent': 'CarrotPilot-Cockpit/1.0 (in-car scene map)'}
TILE_LIMIT = 8 * 1024**2
CACHE_LIMIT = 256 * 1024**2
RESERVE = 1024**3
KEEP = 30 * 86400          # s before a kept tile is requested again
DEMAND = 3.0               # s after the last viewer
MAX_AGE = 2.5              # s a fix may be extrapolated
MAX_ACCURACY = 15.0        # m
MOVING = 2.0               # m/s for a usable course
STANDING = 6.0             # m the car may drift while it keeps its heading


def distance(a, b):
  north = (a[0] - b[0]) * 111320
  return math.hypot(north, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


class Heading:
  """GPS course while driving, the turn rate in between and below walking pace."""
  def __init__(self):
    self.value = self.at = self.position = self.fix = None

  def update(self, now, position, course, speed, yaw_rate, fix):
    dt = 0.0 if self.at is None else now - self.at
    self.at = now
    if not 0 <= dt < 1:
      self.value, dt = None, 0.0
    if self.value is not None and math.isfinite(yaw_rate):
      self.value += yaw_rate * dt
    if course is not None and speed >= MOVING:
      self.position = position
      if self.value is None:
        self.value = course
      elif fix != self.fix:  # once per fix, it does not say more when it is read again
        self.value += math.atan2(math.sin(course - self.value), math.cos(course - self.value)) * 0.35
    elif self.position is None or distance(position, self.position) > STANDING:
      self.value = None  # moved without a course: do not guess
    self.fix = fix
    if self.value is not None:
      self.value %= 2 * math.pi
    return self.value


class PoseReader:
  """One subscriber however many screens watch, idle while none does."""
  def __init__(self):
    self.lock = threading.Lock()
    self.wanted = 0.0
    self.thread = None
    self.pose = None

  def read(self):
    with self.lock:
      self.wanted = time.monotonic()
      if self.thread is None:
        self.thread = threading.Thread(target=self._run, name='scene-map-pose', daemon=True)
        self.thread.start()
      return self.pose

  def _run(self):
    try:
      from openpilot.cereal import messaging
      from openpilot.selfdrive.navigation.helpers import gps_course, latest_gps_source
      sm = messaging.SubMaster(['gpsLocation', 'gpsLocationExternal', 'carState', 'livePose'])
    except Exception:
      return  # not on a device
    heading = Heading()
    while True:
      if time.monotonic() - self.wanted > DEMAND:
        self.pose, heading = None, Heading()
        time.sleep(.5)
        continue
      sm.update(0)
      try:
        pose = self._sample(sm, heading, latest_gps_source, gps_course)
      except Exception:
        pose = None
      with self.lock:
        self.pose = pose
      time.sleep(.1)

  @staticmethod
  def _sample(sm, heading, latest_gps_source, gps_course):
    now, source = time.monotonic(), latest_gps_source(sm)
    if source is None:
      return None
    gps, fix = sm[source], sm.logMonoTime[source]
    if not 0 < gps.horizontalAccuracy <= MAX_ACCURACY:
      return None
    car = sm.valid['carState'] and sm.alive['carState']
    speed = max(0.0, float(sm['carState'].vEgo if car else gps.speed))
    yaw_rate = float(sm['livePose'].angularVelocityDevice.z) if sm.valid['livePose'] and sm.alive['livePose'] else 0.0
    course = gps_course(gps)
    value = heading.update(now, (gps.latitude, gps.longitude), None if course is None else math.radians(course), speed, yaw_rate, fix)
    if value is None:
      return None
    return {'lat': round(gps.latitude, 7), 'lon': round(gps.longitude, 7), 'heading': round(value, 4), 'speed': round(speed, 2),
            'yawRate': round(yaw_rate, 4) if math.isfinite(yaw_rate) else 0.0, 'fix': fix, 'time': now}


def snapshot(pose, now):
  if pose is None:
    return None
  age = now - pose['fix'] * 1e-9
  if not 0 <= age <= MAX_AGE or now - pose['time'] > 1:
    return None
  return {key: pose[key] for key in ('lat', 'lon', 'heading', 'speed', 'yawRate')} | {'age': round(age, 3)}


class SceneTiles:
  def __init__(self, directory, url=TILE_URL):
    self.maps, self.cache, self.url = Path(directory), Path(directory) / 'scene', url
    self.pending = {}
    self.retry = {}

  def installed(self, x, y):
    path = self.maps / (active_country(self.maps) + '.mbtiles')
    try:
      (west, south, east, north), low, high = metadata(path, path.stat().st_mtime_ns)
      n = 1 << ZOOM
      lon = (x + .5) / n * 360 - 180
      lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + .5) / n))))
      if low <= ZOOM <= high and west <= lon <= east and south <= lat <= north:
        return read_tile(path, ZOOM, x, y)
    except (OSError, ValueError, KeyError, sqlite3.Error):
      pass
    return None

  def kept(self, x, y):
    """(gzip data, fresh)"""
    path = self.cache / f'{x}_{y}.gz'
    try:
      return path.read_bytes(), time.time() - path.stat().st_mtime < KEEP  # noqa: TID251 - file times are wall clock
    except OSError:
      return None, False

  def keep(self, x, y, data):
    self.cache.mkdir(parents=True, exist_ok=True)
    if (disk := os.statvfs(self.cache) if hasattr(os, 'statvfs') else None) and disk.f_bavail * disk.f_frsize < RESERVE:
      return
    fd, name = tempfile.mkstemp(prefix='.tile-', dir=self.cache)
    try:
      with os.fdopen(fd, 'wb') as f:
        f.write(data)
      os.replace(name, self.cache / f'{x}_{y}.gz')
    finally:
      with contextlib.suppress(FileNotFoundError):
        os.unlink(name)
    rows = sorted(((p.stat().st_mtime, p.stat().st_size, p) for p in self.cache.glob('*.gz')), reverse=True)
    total = 0
    for _, size, path in rows:
      total += size
      if total > CACHE_LIMIT:
        path.unlink(missing_ok=True)

  async def fetch(self, session, x, y):
    async with session.get(self.url.format(z=ZOOM, x=x, y=y), headers=HEADERS, timeout=aiohttp.ClientTimeout(total=20)) as response:
      if response.status in (204, 404):
        data = b''
      else:
        response.raise_for_status()
        data = bytearray()
        async for part in response.content.iter_chunked(256 * 1024):
          data.extend(part)
          if len(data) > TILE_LIMIT:
            raise ValueError('oversized tile')
    packed = await asyncio.to_thread(gzip.compress, bytes(data), 5)
    with contextlib.suppress(OSError):
      await asyncio.to_thread(self.keep, x, y, packed)
    return packed

  async def get(self, session, x, y):
    """gzip data. A kept tile is better than none when OpenStreetMap cannot be reached."""
    data = await asyncio.to_thread(self.installed, x, y)
    if data is not None:
      return data
    data, fresh = await asyncio.to_thread(self.kept, x, y)
    if fresh or time.monotonic() < self.retry.get((x, y), 0):
      return data
    task = self.pending.get((x, y))
    if task is None:
      task = self.pending[x, y] = asyncio.create_task(self.fetch(session, x, y))
      task.add_done_callback(lambda _: self.pending.pop((x, y), None))
    try:
      return await asyncio.shield(task)
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
      if len(self.retry) > 256:
        self.retry.clear()
      self.retry[x, y] = time.monotonic() + 60
      return data


def near(pose, x, y):
  """Only the surroundings of the car may be requested, this is not a tile proxy."""
  if pose is None:
    return False
  n = 1 << ZOOM
  px = (pose['lon'] + 180) / 360 * n
  py = (1 - math.asinh(math.tan(math.radians(pose['lat']))) / math.pi) / 2 * n
  return abs(math.floor(px) - x) <= 1 and abs(math.floor(py) - y) <= 1


def register(app, directory=None, reader=None):
  reader = reader or PoseReader()
  tiles = SceneTiles(directory if directory is not None else Path(CARROT_DATA_DIR) / 'maps')

  async def pose(_request):
    return web.json_response({'ok': True, 'pose': snapshot(reader.read(), time.monotonic())}, headers={'Cache-Control': 'no-store'})

  async def tile(request):
    x, y = int(request.match_info['x']), int(request.match_info['y'])
    if not near(snapshot(reader.read(), time.monotonic()), x, y):
      raise web.HTTPNotFound()
    data = await tiles.get(request.app['http'], x, y)
    if data is None:
      raise web.HTTPServiceUnavailable()
    return web.Response(body=data, content_type='application/vnd.mapbox-vector-tile',
                        headers={'Cache-Control': 'private, max-age=604800', 'Content-Encoding': 'gzip'})

  app.router.add_get('/api/navigation/scene', pose)
  app.router.add_get('/api/navigation/scene/tiles/{x:\\d{1,5}}/{y:\\d{1,5}}.pbf', tile)
