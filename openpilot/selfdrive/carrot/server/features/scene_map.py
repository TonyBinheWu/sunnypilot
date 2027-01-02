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
import tempfile
import threading
import time

import aiohttp
from aiohttp import web

from openpilot.selfdrive.navigation import courtesy
from openpilot.selfdrive.navigation.last_place import MapPose, snapshot
from openpilot.selfdrive.navigation.road_facts import RoadFacts, RoadLanes
from openpilot.selfdrive.navigation.road_match import RoadMatch
from openpilot.selfdrive.navigation.road_signals import RoadSignals, switched_off
from openpilot.selfdrive.navigation.scene_pose import SERVICES
from openpilot.selfdrive.navigation.scene_world import ZOOM, installed, kept
from ..config import CARROT_DATA_DIR, CARROT_WEB_SETTINGS_PATH

TILE_URL = os.getenv('CARROT_VECTOR_TILE_URL', 'https://vector.openstreetmap.org/shortbread_v1/{z}/{x}/{y}.mvt')
HEADERS = {'User-Agent': 'CarrotPilot-Cockpit/1.0 (in-car scene map)'}
TILE_LIMIT = 8 * 1024**2
CACHE_LIMIT = 256 * 1024**2
RESERVE = 1024**3
DEMAND = 3.0               # s after the last viewer


class PoseReader:
  """One subscriber however many screens watch, idle while none does."""
  def __init__(self, maps=None):
    self.maps = maps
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
      sm = messaging.SubMaster(list(SERVICES))
    except Exception:
      return  # not on a device
    place = MapPose(roads=None if self.maps is None else RoadMatch(self.maps))
    while True:
      # Until the first position nobody else knows where the parked car went, so it is followed while no screen looks as well
      if time.monotonic() - self.wanted > DEMAND and not place.remembered:
        self.pose = None
        time.sleep(.5)
        continue
      sm.update(0)
      try:
        pose = place.sample(sm, latest_gps_source, gps_course)
      except Exception:
        pose = None
      with self.lock:
        self.pose = pose
      time.sleep(.1)


class SceneTiles:
  def __init__(self, directory, url=TILE_URL):
    self.maps, self.cache, self.url = Path(directory), Path(directory) / 'scene', url
    self.pending = {}
    self.retry = {}

  def installed(self, x, y):
    return installed(self.maps, x, y)

  def kept(self, x, y):
    return kept(self.cache, x, y)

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
  maps = directory if directory is not None else Path(CARROT_DATA_DIR) / 'maps'
  reader = reader or PoseReader(maps)
  tiles = SceneTiles(maps)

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

  sources = {}

  def marks():
    place, off = snapshot(reader.read(), time.monotonic()), switched_off(CARROT_WEB_SETTINGS_PATH)
    result = {}
    for name, make in (('signals', RoadSignals), ('places', RoadFacts)):
      result[name] = []
      if place is not None and f'vision_map_{name}' not in off:
        if name not in sources:
          sources[name] = make()
        result[name] = sources[name].around(place['lat'], place['lon'], 700.)
    result['lanes'] = []
    if place is not None:
      if 'lanes' not in sources:
        sources['lanes'] = RoadLanes()
      result['lanes'] = sources['lanes'].around(place['lat'], place['lon'], 1100.)
    return result

  async def signal_places(_request):
    return web.json_response({'ok': True, **await asyncio.to_thread(marks)}, headers={'Cache-Control': 'no-store'})

  async def cases(_request):
    return web.json_response({'ok': True, 'cases': courtesy.read()}, headers={'Cache-Control': 'no-store'})

  app.router.add_get('/api/courtesy', cases)
  app.router.add_get('/api/navigation/scene/signals', signal_places)
  app.router.add_get('/api/navigation/scene', pose)
  app.router.add_get('/api/navigation/scene/tiles/{x:\\d{1,5}}/{y:\\d{1,5}}.pbf', tile)
