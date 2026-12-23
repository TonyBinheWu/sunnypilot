import asyncio
import gzip
import struct

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer
import brotli
import pytest

from openpilot.selfdrive.carrot.server.features.offline_basemap import OfflineMap, installed_info
from openpilot.selfdrive.navigation import versatiles
from openpilot.selfdrive.navigation.shortbread import read_tile

TAIPEI, KINMEN, LONDON = (14, 13724, 7014), (14, 13578, 7043), (14, 8186, 5448)


def container(tiles, *, compression=2):
  pack = {0: bytes, 1: gzip.compress, 2: brotli.compress}[compression]
  body, index = bytearray(66), b''
  for z, x, y in tiles:
    blob, base = pack(b'tile %d %d %d' % (z, x, y)), len(body)
    entries = brotli.compress(struct.pack('>QI', 0, len(blob)))
    body += blob + entries
    index += struct.pack('>BIIBBBBQQI', z, x // 256, y // 256, x % 256, y % 256, x % 256, y % 256, base, len(blob), len(entries))
  packed, at = brotli.compress(index), len(body)
  body += packed
  body[:66] = b'versatiles_v02' + bytes([0x20, compression, 0, 14]) + bytes(16) + struct.pack('>4Q', 0, 0, at, len(packed))
  return bytes(body)


def serve(data, run, *, status=206, etags=None):
  async def main():
    requests = []

    async def planet(request):
      start, end = (int(n) for n in request.headers['Range'][6:].split('-'))
      requests.append((start, end))
      tag = etags.pop(0) if etags else '"a"'
      return web.Response(status=status, body=data[start:end + 1], headers={'Content-Range': f'bytes {start}-{end}/{len(data)}', 'ETag': tag})

    app = web.Application()
    app.router.add_get('/planet', planet)
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
      await run(session, str(server.make_url('/planet')), requests)
  asyncio.run(main())


@pytest.mark.parametrize('compression', [0, 1, 2])
def test_only_the_country_is_copied(tmp_path, compression):
  async def run(session, url, requests):
    seen = []
    await versatiles.extract(session, 'taiwan', tmp_path / 'map', lambda *a: seen.append(a), url)
    assert seen[0][0] == 0 and seen[-1][0] == seen[-1][1] > 0
    assert len(requests) == 2 + 2 * 2  # header, index, and an index and a span for each of the two places
  serve(container([TAIPEI, KINMEN, LONDON], compression=compression), run)
  path = tmp_path / 'map'
  for z, x, y in (TAIPEI, KINMEN):
    assert gzip.decompress(read_tile(path, z, x, y)) == b'tile %d %d %d' % (z, x, y)
  assert read_tile(path, *LONDON) is None
  assert installed_info(path)['maxZoom'] == 14


@pytest.mark.parametrize('case', ['replaced', 'whole', 'format', 'empty'])
def test_bad_sources_are_rejected(tmp_path, case):
  data = container([LONDON] if case == 'empty' else [TAIPEI])
  if case == 'format':
    data = data[:14] + b'\x10' + data[15:]

  async def run(session, url, _):
    if case == 'empty':
      await versatiles.extract(session, 'taiwan', tmp_path / 'map', lambda *a: None, url)
      with pytest.raises(ValueError):
        installed_info(tmp_path / 'map')
    else:
      with pytest.raises(ValueError):
        await versatiles.extract(session, 'taiwan', tmp_path / 'map', lambda *a: None, url)
  serve(data, run, status=200 if case == 'whole' else 206, etags=['"a"', '"b"'] if case == 'replaced' else None)


def test_neighbouring_tiles_share_a_request():
  sizes = [1000, 1000, versatiles.SPAN - 1000, 10]
  offsets = [0, 1000, 2000, 2000 + sizes[2] + versatiles.GAP + 1]
  index = b''.join(struct.pack('>QI', o, n) for o, n in zip(offsets, sizes, strict=True)) + struct.pack('>QI', 0, 0)
  block = 14, 100, 200, 5, 7000, 1 << 30, 0, [(100, 200, 104, 200)]
  spans = list(versatiles.spans(block, index))
  assert [len(s.tiles) for s in spans] == [2, 1, 1]
  assert spans[0].start == 7000 and spans[-1].end == 7000 + offsets[3] + 10
  with pytest.raises(ValueError):
    list(versatiles.spans((*block[:5], 100, 0, block[7]), index))


def test_refused_package_falls_back_to_the_planet_file(tmp_path, monkeypatch):
  async def run(session, url, _):
    class Session:
      def get(self, address, **kwargs):
        return session.get(url if address == versatiles.URL else url.replace('planet', 'missing'), **kwargs)
    store = OfflineMap(tmp_path / 'maps')
    store.start(Session(), 'taiwan')
    await store.task
    assert store.stage == 'idle' and store.installed['country'] == 'taiwan' and not store.partial.exists()
    monkeypatch.setattr(OfflineMap, 'check_space', lambda self, size: (_ for _ in ()).throw(versatiles.Space()))
    store.start(Session(), 'taiwan')
    await store.task
    assert store.stage == 'space' and store.installed  # the previous map stays
  serve(container([TAIPEI, KINMEN]), run)
