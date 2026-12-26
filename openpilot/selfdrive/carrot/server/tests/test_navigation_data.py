import asyncio
import hashlib
import io
import json
import tarfile
import zipfile

import pytest
import zstandard
from aiohttp import ClientSession, web
from aiohttp.test_utils import TestServer

from openpilot.selfdrive.carrot.server.features import navigation_data as nd
from openpilot.selfdrive.navigation.places import VERSION


def tar(name='index.bin', extra=b''):
  out = io.BytesIO()
  with tarfile.open(fileobj=out, mode='w') as archive:
    for n, data in ((name, b'i'), ('2/1.gph', b'road' * 1000 + extra)):
      row = tarfile.TarInfo(n)
      row.size = len(data)
      archive.addfile(row, io.BytesIO(data))
  return out.getvalue()


def places(tmp_path):
  import sqlite3
  path = tmp_path / 'p.sqlite'
  path.unlink(missing_ok=True)
  db = sqlite3.connect(path)
  db.execute('CREATE TABLE meta (key, value)')
  db.execute("INSERT INTO meta VALUES ('version', ?)", (VERSION,))
  db.commit()
  db.close()
  return path.read_bytes()


def wheel(names=('valhalla/__init__.py', 'valhalla/_valhalla.so', 'pyvalhalla.libs/a.so', 'valhalla/bin/valhalla_service', 'other/x.py')):
  out = io.BytesIO()
  with zipfile.ZipFile(out, 'w') as archive:
    for n in names:
      archive.writestr(n, n)
  return out.getvalue()


class Host:
  def __init__(self, tmp_path):
    self.root = tmp_path / 'routing'
    self.files, self.asked, self.breaks = {}, [], 0
    self.publish('2026-12-01', tar(), places(tmp_path))
    self.engine = wheel()

  def publish(self, built, roads, search):
    files = {}
    for kind, data in (('roads', roads), ('places', search)):
      packed = zstandard.ZstdCompressor().compress(data)
      self.files[kind + '.zst'] = packed
      files[kind] = {'name': kind + '.zst', 'bytes': len(packed), 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    self.manifest = {'version': 1, 'country': 'taiwan', 'built': built, 'files': files}

  async def answer(self, request):
    name = request.match_info['name']
    self.asked.append(name)
    data = {'navigation-taiwan.json': json.dumps(self.manifest).encode(), 'engine.whl': self.engine, **self.files}.get(name)
    if data is None:
      raise web.HTTPNotFound()
    begin = int(request.headers.get('Range', 'bytes=0-')[6:-1])
    response = web.StreamResponse(status=206 if begin else 200)
    if self.breaks and name.endswith('.zst') and len(data) - begin > 10:
      self.breaks -= 1
      response.content_length = len(data) - begin
      await response.prepare(request)
      await response.write(data[begin:begin + 10])
      request.transport.close()
      return response
    await response.prepare(request)
    await response.write(data[begin:])
    return response

  def run(self, newer=False, change=None):
    async def go():
      app = web.Application()
      app.router.add_get('/{name}', self.answer)
      server = TestServer(app)
      await server.start_server()
      engine = {'url': str(server.make_url('/engine.whl')), 'bytes': len(self.engine), 'sha256': hashlib.sha256(self.engine).hexdigest()}
      store = nd.NavigationData(self.root, str(server.make_url('')).rstrip('/'), engine)
      if change:
        change(store)
      async with ClientSession() as session:
        store.start(session, newer)
        await store.task
      await server.close()
      return store
    self.asked.clear()
    return asyncio.run(go())


@pytest.fixture
def host(tmp_path, monkeypatch):
  monkeypatch.setattr(nd, 'RESERVE', 0)

  async def quick(_seconds, sleep=asyncio.sleep):
    await sleep(0)
  monkeypatch.setattr(nd.asyncio, 'sleep', quick)
  return Host(tmp_path)


def left(root):
  return sorted(p.name for p in root.iterdir())


def test_everything_is_installed_once(host):
  status = host.run().status()
  assert status['stage'] == 'idle' and status['ready'] and status['built'] == '2026-12-01' and status['received'] == status['total']
  assert left(host.root) == ['installed.json', 'lib', 'taiwan.places', 'taiwan.tar']
  assert sorted(p.name for p in (host.root / 'lib/valhalla').iterdir()) == ['__init__.py', '_valhalla.so']
  assert not (host.root / 'lib/other').exists()
  host.run()
  assert host.asked == ['navigation-taiwan.json']


def test_newer_roads_replace_only_what_changed(host, tmp_path):
  host.run()
  host.publish('2027-01-03', tar(extra=b'new'), places(tmp_path))
  assert host.run(newer=True).status()['built'] == '2027-01-03'
  assert host.asked == ['navigation-taiwan.json', 'roads.zst']
  host.publish('2026-11-01', tar(extra=b'old'), places(tmp_path))
  assert host.run(newer=True).status()['built'] == '2027-01-03' and host.asked == ['navigation-taiwan.json']


def test_a_search_file_of_an_earlier_version_is_replaced(host, monkeypatch):
  host.run()
  from openpilot.selfdrive.navigation import places as module
  monkeypatch.setattr(module, 'VERSION', 'next')
  store = nd.NavigationData(host.root)
  assert not store.status()['ready'] and not store.status()['search'] and store.status()['routes']
  assert host.run().stage == 'failed' and host.asked == ['navigation-taiwan.json', 'places.zst']


def test_a_broken_connection_is_continued(host):
  host.breaks = 4
  assert host.run().status()['ready']
  assert host.asked.count('roads.zst') + host.asked.count('places.zst') == 6


@pytest.mark.parametrize('damage', ['roads', 'tar', 'engine', 'path', 'longer', 'manifest'])
def test_damaged_files_change_nothing(host, damage):
  host.run()
  before = {p.name: p.read_bytes() for p in host.root.iterdir() if p.is_file()}
  if damage == 'roads':
    host.publish('2027-01-01', tar(extra=b'x'), b'')
    host.manifest['files']['roads']['sha256'] = '0' * 64
  elif damage == 'tar':
    host.publish('2027-01-01', tar('other'), b'x')
  elif damage == 'longer':
    host.publish('2027-01-01', tar(extra=b'y'), b'x')
    host.manifest['files']['roads']['size'] -= 1
  elif damage == 'manifest':
    host.manifest['files']['roads']['name'] = '../../x'
  if damage in ('engine', 'path'):
    host.engine = wheel(('valhalla/__init__.py', 'valhalla/../../../evil.py')) if damage == 'path' else b'no zip at all'
  store = host.run()
  assert store.stage == 'failed'
  assert {p.name: p.read_bytes() for p in host.root.iterdir() if p.is_file()} == before
  assert (host.root / 'lib/valhalla/__init__.py').is_file() and not (host.root.parent / 'evil.py').exists()


def test_another_engine_than_ours_is_refused(host):
  store = host.run(change=lambda s: s.engine.update(sha256='1' * 64))
  assert store.stage == 'failed' and not (host.root / 'lib').exists()


def test_missing_release_and_full_disk_are_told(host, monkeypatch):
  host.files.clear()
  assert host.run().stage == 'unavailable'
  monkeypatch.setattr(nd, 'RESERVE', 1 << 60)
  host.run(change=lambda s: None)
  assert host.run().stage in ('space', 'unavailable')


def test_the_pinned_engine_is_from_the_package_index():
  assert nd.ENGINE['url'].startswith('https://files.pythonhosted.org/') and len(nd.ENGINE['sha256']) == 64 and nd.ENGINE['url'].endswith('aarch64.whl')
