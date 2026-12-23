"""Install and select bounded, redistributable country OSM packages."""
import asyncio
import contextlib
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
import struct

import aiohttp
from aiohttp import web

from openpilot.common.big_model_catalog import atomic_json
from openpilot.selfdrive.navigation import versatiles
from openpilot.selfdrive.navigation.shortbread import COUNTRIES, active_country, database, read_tile
from ..config import CARROT_DATA_DIR

LIMIT = 1024**3
RESERVE = 512 * 1024**2
AUTO_FIRST, AUTO_RETRY = 90, 6 * 3600  # seconds
AUTO_COUNTRIES = {'Asia/Taipei': 'taiwan', 'Asia/Seoul': 'south-korea'}


def inspect_package(path):
  with database(path) as db:
    if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
      raise ValueError("damaged map")
    meta = dict(db.execute("SELECT name, value FROM metadata"))
    if meta.get("format") != "pbf" or meta.get("name") != "Shortbread":
      raise ValueError("unexpected map format")
    bounds = [float(x) for x in meta["bounds"].split(",")]
    min_zoom, max_zoom = int(meta['minzoom']), int(meta['maxzoom'])
    if len(bounds) != 4 or not (-180 <= bounds[0] < bounds[2] <= 180 and -85.1 <= bounds[1] < bounds[3] <= 85.1 and 0 <= min_zoom <= max_zoom <= 20):
      raise ValueError("invalid map limits")
    sample = db.execute("SELECT tile_data FROM tiles LIMIT 1").fetchone()
    if not sample or sample[0][:2] != b"\x1f\x8b":
      raise ValueError("missing vector tiles")
    return {'bounds': bounds, 'minZoom': min_zoom, 'maxZoom': max_zoom}


AUTO_TASK = web.AppKey('offline_map_install', asyncio.Task)


class OfflineMap:
  def __init__(self, directory):
    self.directory = Path(directory)
    self.country = active_country(self.directory)
    self.path = self.directory / (self.country + '.mbtiles')
    self.partial = self.path.with_suffix('.download')
    self.task = None
    self.received = self.total = 0
    self.stage = 'idle'
    self.installed = None
    self.lock = asyncio.Lock()

  async def metadata(self):
    async with self.lock:
      if self.installed is None and self.path.is_file():
        try:
          self.installed = dict(await asyncio.to_thread(installed_info, self.path), country=self.country)
        except (OSError, ValueError, KeyError, sqlite3.Error):
          self.stage = 'invalid'
      return self.installed

  def status(self):
    return {'stage': self.stage, 'countries': list(COUNTRIES), 'installed': self.installed, 'received': self.received, 'total': self.total}

  def start(self, session, country='taiwan'):
    if country not in COUNTRIES:
      raise ValueError('Unsupported country')
    if self.task is None or self.task.done():
      self.received = self.total = 0
      self.stage = 'downloading'
      self.task = asyncio.create_task(self.download(session, country))

  async def activate(self, country, path, info):
    async with self.lock:
      atomic_json(self.directory / 'active.json', {'country': country})
      self.path, self.country = path, country
      self.installed, self.stage = dict(info, country=country), 'idle'

  async def download(self, session, country):
    target = self.directory / (country + '.mbtiles')
    self.partial = target.with_suffix('.download')
    try:
      self.path.parent.mkdir(parents=True, exist_ok=True)
      self.partial.unlink(missing_ok=True)
      if target != self.path and target.is_file():
        try:
          info = await asyncio.to_thread(installed_info, target)
        except (ValueError, KeyError, sqlite3.Error):
          pass
        else:
          await self.activate(country, target, info)
          return
      url = f'https://download.geofabrik.de/{COUNTRIES[country]}/{country}/{country}-shortbread-1.0.mbtiles'
      async with session.get(url, timeout=aiohttp.ClientTimeout(total=1800, sock_read=45)) as response:
        response.raise_for_status()
        self.total = response.content_length or 0
        if self.total < 0 or self.total > LIMIT:
          raise ValueError("invalid package size")
        if shutil.disk_usage(self.path.parent).free < self.total + RESERVE:
          self.stage = 'space'
          return
        next_space_check = 0
        with self.partial.open('wb') as out:
          async for chunk in response.content.iter_chunked(256 * 1024):
            size = self.received + len(chunk)
            if size > (self.total or LIMIT):
              raise ValueError("package too large")
            if size >= next_space_check:
              if shutil.disk_usage(self.path.parent).free < RESERVE + len(chunk):
                self.stage = 'space'
                return
              next_space_check = size + 1024**2
            out.write(chunk)
            self.received = size
        if not self.received or (self.total and self.received != self.total):
          raise ValueError("incomplete package")
      await self.accept(country, target)
    except aiohttp.ClientResponseError:
      await self.extract(session, country, target)  # the package is refused or has moved
    except (OSError, ValueError, KeyError, sqlite3.Error, TimeoutError, aiohttp.ClientError):
      self.stage = 'failed'
    finally:
      self.partial.unlink(missing_ok=True)


  def check_space(self, size):
    if shutil.disk_usage(self.directory).free < size + RESERVE:
      raise versatiles.Space()

  async def extract(self, session, country, target):
    """The same map, cut out of the planet file."""
    self.received = self.total = 0
    self.partial.unlink(missing_ok=True)

    def progress(received, total):
      if total > LIMIT:
        raise ValueError('package too large')
      if not received or received // 1024**2 != self.received // 1024**2:
        self.check_space(1.3 * (total - received))
      self.received, self.total = received, total

    try:
      await versatiles.extract(session, country, self.partial, progress)
      await self.accept(country, target)
    except* versatiles.Space:
      self.stage = 'space'
    except* aiohttp.ClientResponseError:
      self.stage = 'unavailable'
    except* (OSError, ValueError, KeyError, IndexError, struct.error, sqlite3.Error, TimeoutError, aiohttp.ClientError, EOFError, ImportError):
      self.stage = 'failed'

  async def accept(self, country, target):
    self.stage = 'verifying'
    info = await asyncio.to_thread(installed_info, self.partial)
    self.partial.replace(target)
    await self.activate(country, target, info)

  async def receive(self, content, size, country):
    """A package the user downloaded elsewhere."""
    target = self.directory / (country + '.mbtiles')
    self.partial = target.with_suffix('.download')
    self.received, self.total, self.stage = 0, size, 'uploading'
    try:
      self.directory.mkdir(parents=True, exist_ok=True)
      self.check_space(size)
      with self.partial.open('wb') as out:
        async for chunk in content.iter_chunked(256 * 1024):
          self.received += len(chunk)
          if self.received > size:
            raise ValueError('package too large')
          await asyncio.to_thread(out.write, chunk)
      if self.received != size:
        raise ValueError('incomplete package')
      await self.accept(country, target)
    except versatiles.Space:
      self.stage = 'space'
    except (OSError, ValueError, KeyError, sqlite3.Error, aiohttp.ClientError):
      self.stage = 'badfile'
    finally:
      if self.stage in ('uploading', 'verifying'):
        self.stage = 'idle'  # the browser went away
      self.partial.unlink(missing_ok=True)

  async def cancel(self):
    if self.task and not self.task.done():
      self.task.cancel()
      with contextlib.suppress(asyncio.CancelledError):
        await self.task
      self.stage = 'idle'


def automatic_country(params):
  """The country to install without being asked, only parked and on an unmetered network."""
  if params is None:
    return None
  try:
    if not params.get_bool('IsOffroad') or params.get('NetworkMetered') is not False:
      return None
    return AUTO_COUNTRIES.get(params.get('TimezoneName'))
  except Exception:
    return None


async def keep_installed(store, app, first=AUTO_FIRST, retry=AUTO_RETRY):
  """Maps are offline by default: fetch the country map once, and try again later while the server has none."""
  wait = first
  while True:
    await asyncio.sleep(wait)
    if await store.metadata() is None and store.stage != 'invalid':
      country = await asyncio.to_thread(automatic_country, app.get('params'))
      if country is None:
        wait = first
        continue
      store.start(app['http'], country)
      await asyncio.wait([store.task])
    wait = retry


def installed_info(path):
  info = inspect_package(path)
  stat = path.stat()
  return dict(info, bytes=stat.st_size, version=str(stat.st_mtime_ns),
              installedAt=datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat())


def register(app, directory=None):
  store = OfflineMap(directory if directory is not None else Path(CARROT_DATA_DIR) / 'maps')

  async def status(_):
    await store.metadata()
    return web.json_response(store.status(), headers={'Cache-Control': 'no-store'})

  async def install(request):
    if request.content_type != 'application/json' or request.headers.get('Sec-Fetch-Site') == 'cross-site':
      raise web.HTTPBadRequest()
    await store.metadata()
    try:
      body = await request.json()
      country = body.get('country', 'taiwan')
      if not isinstance(country, str) or country not in COUNTRIES:
        raise ValueError()
    except (ValueError, AttributeError):
      raise web.HTTPBadRequest() from None
    store.start(request.app['http'], country)
    return web.json_response(store.status(), status=202, headers={'Cache-Control': 'no-store'})

  async def upload(request):
    country = request.query.get('country', 'taiwan')
    size = request.content_length or 0
    if (country not in COUNTRIES or request.content_type != 'application/octet-stream' or not 0 < size <= LIMIT
        or request.headers.get('Sec-Fetch-Site') == 'cross-site'):
      raise web.HTTPBadRequest()
    await store.metadata()
    if store.task and not store.task.done():
      raise web.HTTPConflict()
    store.task = asyncio.create_task(store.receive(request.content, size, country))
    try:
      await store.task
    except asyncio.CancelledError:
      store.task.cancel()
      raise
    ok = store.stage == 'idle'
    return web.json_response(store.status() | {'ok': ok}, status=200 if ok else 422, headers={'Cache-Control': 'no-store'})

  async def cancel(request):
    if request.headers.get('Sec-Fetch-Site') == 'cross-site':
      raise web.HTTPBadRequest()
    await store.cancel()
    return web.json_response(store.status(), headers={'Cache-Control': 'no-store'})

  async def tile(request):
    try:
      z, x, y = (int(request.match_info[k]) for k in ('z', 'x', 'y'))
      if not 0 <= z <= 20 or not (0 <= x < 1 << z and 0 <= y < 1 << z) or not store.path.is_file():
        raise web.HTTPNotFound()
      data = await asyncio.to_thread(read_tile, store.path, z, x, y)
    except (ValueError, OverflowError, sqlite3.Error):
      raise web.HTTPBadRequest() from None
    headers = {'Cache-Control': 'private, max-age=86400'}
    if data is None:
      return web.Response(status=204, headers=headers)
    return web.Response(body=data, content_type='application/vnd.mapbox-vector-tile', headers={**headers, 'Content-Encoding': 'gzip'})

  async def begin(app):
    app[AUTO_TASK] = asyncio.create_task(keep_installed(store, app))

  async def stop(app):
    if task := app.get(AUTO_TASK):
      task.cancel()
      with contextlib.suppress(asyncio.CancelledError):
        await task
    if store.task and not store.task.done():
      store.task.cancel()
      with contextlib.suppress(asyncio.CancelledError):
        await store.task

  if directory is None:
    app.on_startup.append(begin)
  app.on_cleanup.append(stop)
  app.router.add_get('/api/navigation/offline', status)
  app.router.add_post('/api/navigation/offline', install)
  app.router.add_post('/api/navigation/offline/upload', upload)
  app.router.add_delete('/api/navigation/offline/download', cancel)
  app.router.add_get('/api/navigation/offline/tiles/{z:\\d+}/{x:\\d+}/{y:\\d+}.pbf', tile)
