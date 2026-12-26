"""Installs what the device needs to search and to calculate routes by itself: OpenStreetMap roads and addresses, and Valhalla.

The data is built from OpenStreetMap by .github/workflows/navigation-data.yaml and kept as a release of this repository.
Valhalla comes from the Python package index; its checksum is part of this file, so no other program can take its place.
Nothing about the car, its position or its destinations is sent.
"""
import asyncio
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tarfile
import zipfile

import aiohttp
from aiohttp import web

from openpilot.common.big_model_catalog import atomic_json
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.navd import offline_route
from .offline_basemap import automatic_country

SOURCE = os.environ.get('CARROT_NAVIGATION_DATA_URL', 'https://github.com/TonyBinheWu/sunnypilot/releases/download/navigation-data')
ENGINE = {'version': '3.9.3', 'bytes': 34904374, 'sha256': 'ae53672819129a7dbe18c097d5413cb35b289503d9d289816431955c652b1cd8',
          'url': 'https://files.pythonhosted.org/packages/22/24/1d84917eb27c89e077998fddfff2d56c45c558735abfc81fe2f120007913/' +
                 'pyvalhalla-3.9.3-cp312-abi3-manylinux_2_28_aarch64.whl'}
COUNTRY = 'taiwan'
FILES = {'roads': f'{COUNTRY}.tar', 'places': f'{COUNTRY}.places'}  # what they are called on the device
LIMIT = 2 * 1024**3
RESERVE = 1024**3
FIRST, RETRY = 150, 6 * 3600   # s
RENEW = 25 * 86400             # s between two looks for newer roads
SHA = re.compile(r'[0-9a-f]{64}')


class Space(OSError):
  pass


def check_manifest(value):
  """{'built': date, 'files': {kind: {name, bytes, sha256, size}}}. bytes: as downloaded, size and sha256: unpacked."""
  datetime.fromisoformat(value['built'])
  files = {}
  for kind in FILES:
    row = value['files'][kind]
    if (not re.fullmatch(r'[\w.-]{1,80}', row['name']) or not SHA.fullmatch(row['sha256']) or
        any(type(row[k]) is not int or not 0 < row[k] <= LIMIT for k in ('bytes', 'size'))):
      raise ValueError('manifest')
    files[kind] = {k: row[k] for k in ('name', 'bytes', 'size', 'sha256')}
  if value.get('version') != 1 or value.get('country') != COUNTRY:
    raise ValueError('manifest')
  return {'built': value['built'], 'files': files}


def unpack_engine(package, target):
  """Only the library itself, without the tools that build maps."""
  shutil.rmtree(target, ignore_errors=True)
  with zipfile.ZipFile(package) as archive:
    for item in archive.infolist():
      parts = Path(item.filename).parts
      if item.is_dir() or not parts or parts[0] not in ('valhalla', 'pyvalhalla.libs') or 'bin' in parts:
        continue
      if '..' in parts or item.filename.startswith(('/', '\\')):
        raise ValueError('path')
      path = target.joinpath(*parts)
      path.parent.mkdir(parents=True, exist_ok=True)
      with archive.open(item) as source, path.open('wb') as out:
        shutil.copyfileobj(source, out)
  if not (target / 'valhalla/__init__.py').is_file():
    raise ValueError('engine')


def check_file(kind, path):
  if kind == 'places':
    from openpilot.selfdrive.navigation.places import Places
    Places(path).close()
  else:
    with tarfile.open(path) as archive:  # Valhalla maps the tar itself, its index comes first
      if archive.next().name != 'index.bin':
        raise ValueError('roads')


def usable(path):
  """A search file of an earlier version is there but answers nothing."""
  try:
    check_file('places', path)
    return True
  except Exception:  # noqa: BLE001 - sqlite has errors of its own for a damaged file
    return False


class NavigationData:
  def __init__(self, root, source=SOURCE, engine=ENGINE):
    self.root, self.source, self.engine = Path(root), source, engine
    self.stage, self.received, self.total, self.task = 'idle', 0, 0, None

  def saved(self):
    try:
      value = json.loads((self.root / 'installed.json').read_text(encoding='utf-8'))
      return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
      return {}

  def status(self):
    saved = self.saved()
    present = {kind: (self.root / name).is_file() for kind, name in FILES.items()}
    present['places'] = present['places'] and usable(self.root / FILES['places'])
    engine = (self.root / 'lib/valhalla/__init__.py').is_file()
    size = sum((self.root / name).stat().st_size for kind, name in FILES.items() if present[kind])
    return {'stage': self.stage, 'received': self.received, 'total': self.total, 'ready': engine and all(present.values()),
            'search': present['places'], 'routes': engine and present['roads'], 'bytes': size, 'built': saved.get('built'), 'country': COUNTRY}

  def start(self, session, newer=False):
    if self.task is None or self.task.done():
      self.stage, self.received, self.total = 'downloading', 0, 0
      self.task = asyncio.create_task(self.install(session, newer))

  async def cancel(self):
    if self.task and not self.task.done():
      self.task.cancel()
      with contextlib.suppress(asyncio.CancelledError):
        await self.task
      self.stage = 'idle'

  async def install(self, session, newer=False):
    """newer: only when the server has newer roads than the installed ones."""
    try:
      self.root.mkdir(parents=True, exist_ok=True)
      async with session.get(f'{self.source}/navigation-{COUNTRY}.json', timeout=aiohttp.ClientTimeout(total=30)) as response:
        response.raise_for_status()
        manifest = check_manifest(json.loads(await response.content.read(65536)))
      saved = self.saved()
      files = {k: r for k, r in manifest['files'].items() if saved.get(k) != r['sha256'] or not (self.root / FILES[k]).is_file() or k == 'places' and not usable(self.root / FILES[k])}
      engine = saved.get('engine') != self.engine['sha256'] or not (self.root / 'lib/valhalla/__init__.py').is_file()
      if newer and saved.get('built', '') >= manifest['built']:
        files = {}
      self.total = sum(r['bytes'] for r in files.values()) + (self.engine['bytes'] if engine else 0)
      need = sum(r['size'] for r in files.values()) + (5 * self.engine['bytes'] if engine else 0)
      if shutil.disk_usage(self.root).free < need + RESERVE:
        raise Space()
      if engine:
        await self.fetch_engine(session)
        saved['engine'] = self.engine['sha256']
        atomic_json(self.root / 'installed.json', saved)
      for kind, row in files.items():
        await self.fetch_data(session, kind, row)
        saved[kind] = row['sha256']
        atomic_json(self.root / 'installed.json', saved)
      saved['built'], self.stage = max(manifest['built'], saved.get('built') or ''), 'idle'
      atomic_json(self.root / 'installed.json', saved)
    except Space:
      self.stage = 'space'
    except aiohttp.ClientResponseError:
      self.stage = 'unavailable'
    except Exception:  # noqa: BLE001 - zip, tar, zstandard and sqlite have errors of their own for damaged files
      cloudlog.exception('navigation data')
      self.stage = 'failed'
    finally:
      for leftover in (*self.root.glob('.*.part'), *self.root.glob('.*.new')):
        shutil.rmtree(leftover) if leftover.is_dir() else leftover.unlink(missing_ok=True)

  async def receive(self, session, url, size, write):
    """Downloads exactly size bytes and gives them to write. Goes on after a broken connection."""
    done = failures = 0
    while done < size:
      headers = {'Range': f'bytes={done}-', 'Accept-Encoding': 'identity'} if done else {'Accept-Encoding': 'identity'}
      try:
        async with session.get(url, headers=headers, timeout=aiohttp.ClientTimeout(total=3600, sock_read=30)) as response:
          response.raise_for_status()
          if done and response.status != 206:
            raise ValueError('range')
          async for chunk in response.content.iter_chunked(1 << 18):
            done += len(chunk)
            if done > size:
              raise ValueError('size')
            await asyncio.to_thread(write, chunk)
            self.received += len(chunk)
            failures = 0
      except aiohttp.ClientResponseError:
        raise
      except (aiohttp.ClientError, TimeoutError):
        failures += 1
        if failures > 5:
          raise
        await asyncio.sleep(2 * failures)
      else:
        if done < size:
          raise ValueError('incomplete')

  async def fetch_engine(self, session):
    part, new = self.root / '.engine.part', self.root / '.lib.new'
    digest = hashlib.sha256()
    with part.open('wb') as out:
      await self.receive(session, self.engine['url'], self.engine['bytes'], lambda chunk: (digest.update(chunk), out.write(chunk)))
    if digest.hexdigest() != self.engine['sha256']:
      raise ValueError('checksum')
    await asyncio.to_thread(unpack_engine, part, new)
    old = self.root / '.lib-old.new'
    shutil.rmtree(old, ignore_errors=True)
    if (self.root / 'lib').exists():
      (self.root / 'lib').rename(old)
    new.rename(self.root / 'lib')

  async def fetch_data(self, session, kind, row):
    import zstandard
    new = self.root / f'.{kind}.new'
    digest, size = hashlib.sha256(), 0
    with new.open('wb') as out:
      unpack = zstandard.ZstdDecompressor(max_window_size=1 << 27).decompressobj()

      def write(chunk):
        nonlocal size
        data = unpack.decompress(chunk)
        size += len(data)
        if size > row['size']:
          raise ValueError('size')
        digest.update(data)
        out.write(data)
      await self.receive(session, f"{self.source}/{row['name']}", row['bytes'], write)
      out.flush()
      os.fsync(out.fileno())
    if size != row['size'] or digest.hexdigest() != row['sha256']:
      raise ValueError('checksum')
    self.stage = 'verifying'
    await asyncio.to_thread(check_file, kind, new)
    os.replace(new, self.root / FILES[kind])  # a running route calculation keeps the old file until it rests
    self.stage = 'downloading'


async def keep_installed(store, app, first=FIRST, retry=RETRY):
  """Parked in this country and on an unmetered network the data comes by itself, and newer roads about once a month."""
  wait = first
  while True:
    await asyncio.sleep(wait)
    wait = first
    if await asyncio.to_thread(automatic_country, app.get('params')) != COUNTRY:
      continue
    wait, status = retry, await asyncio.to_thread(store.status)
    if status['ready']:
      built = status['built']
      try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(built).replace(tzinfo=timezone.utc)).total_seconds()
      except (TypeError, ValueError):
        continue  # put there by hand
      if age < RENEW:
        continue
    store.start(app['http'], newer=status['ready'])
    await asyncio.wait([store.task])


TASK = web.AppKey('navigation_data_install', asyncio.Task)


def register(app, root=None):
  store = NavigationData(root if root is not None else offline_route.ROOT)

  def answer(status=200):
    return web.json_response({'ok': True, **store.status()}, status=status, headers={'Cache-Control': 'no-store'})

  async def status(_):
    return answer()

  async def install(request):
    if request.content_type != 'application/json' or request.headers.get('Sec-Fetch-Site') == 'cross-site':
      raise web.HTTPBadRequest()
    store.start(request.app['http'])
    return answer(202)

  async def cancel(request):
    if request.headers.get('Sec-Fetch-Site') == 'cross-site':
      raise web.HTTPBadRequest()
    await store.cancel()
    return answer()

  async def begin(app):
    app[TASK] = asyncio.create_task(keep_installed(store, app))

  async def stop(app):
    for task in (app.get(TASK), store.task):
      if task and not task.done():
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
          await task

  if root is None:
    app.on_startup.append(begin)
  app.on_cleanup.append(stop)
  app.router.add_get('/api/navigation/data', status)
  app.router.add_post('/api/navigation/data', install)
  app.router.add_delete('/api/navigation/data', cancel)
  return store
