import asyncio
import contextlib
import gzip
import sqlite3
from contextlib import closing

import aiohttp
import pytest

from openpilot.selfdrive.carrot.server.features.offline_basemap import (
  OfflineMap, automatic_country, installed_info, keep_installed, read_tile,
)


def sample(path):
  with closing(sqlite3.connect(path)) as db:
    db.execute('CREATE TABLE metadata(name TEXT, value TEXT)')
    db.executemany('INSERT INTO metadata VALUES(?,?)', [('name', 'Shortbread'), ('format', 'pbf'), ('minzoom', '0'),
                                                       ('maxzoom', '14'), ('bounds', '118,20,123,27')])
    db.execute('CREATE TABLE tiles(zoom_level, tile_column, tile_row, tile_data)')
    db.execute('INSERT INTO tiles VALUES(3,5,6,?)', (gzip.compress(b'example'),))
    db.commit()


class Transfer:
  def __init__(self, data, total=None):
    self.data = data
    self.content_length = len(data) if total is None else total
    self.content = self
    self.requests = 0

  def get(self, *_args, **_kwargs):
    self.requests += 1
    return self

  async def __aenter__(self):
    return self

  async def __aexit__(self, *_args):
    pass

  def raise_for_status(self):
    pass

  async def iter_chunked(self, _):
    yield self.data


def test_download_persists_deduplicates_and_preserves_previous_map(tmp_path):
  source = tmp_path / 'source'
  sample(source)
  first = source.read_bytes()
  store = OfflineMap(tmp_path / 'maps')

  async def run():
    transfer = Transfer(first)
    store.start(transfer)
    store.start(transfer)
    await store.task
    assert transfer.requests == 1 and store.installed['bytes'] == len(first)
    original = store.installed.copy()
    for broken in (Transfer(first[:100], len(first)), Transfer(b'not a package')):
      store.start(broken)
      await store.task
      assert store.stage == 'failed' and not store.partial.exists()
      assert store.path.read_bytes() == first and store.installed == original
    assert await OfflineMap(store.path.parent).metadata() == original
    chunked = Transfer(first)
    chunked.content_length = None
    store.start(chunked)
    await store.task
    assert store.stage == 'idle' and store.installed['bytes'] == len(first)
  asyncio.run(run())
  assert gzip.decompress(read_tile(store.path, 3, 5, 1)) == b'example'
  assert read_tile(store.path, 3, 5, 6) is None


def test_reject_invalid_bounds(tmp_path):
  archive = tmp_path / 'map'
  sample(archive)
  with closing(sqlite3.connect(archive)) as db:
    db.execute("UPDATE metadata SET value='0,90,25,180' WHERE name='bounds'")
    db.commit()
  with pytest.raises(ValueError):
    installed_info(archive)


class Params:
  def __init__(self, **values):
    self.values = {'IsOffroad': True, 'NetworkMetered': False, 'TimezoneName': 'Asia/Taipei'} | values

  def get(self, key):
    return self.values[key]

  get_bool = get


def test_only_a_parked_unmetered_device_in_a_known_country_installs_by_itself():
  assert automatic_country(Params()) == 'taiwan'
  assert automatic_country(Params(TimezoneName='Asia/Seoul')) == 'south-korea'
  for other in ({'IsOffroad': False}, {'NetworkMetered': True}, {'NetworkMetered': None}, {'TimezoneName': ''}):
    assert automatic_country(Params(**other)) is None
  assert automatic_country(None) is None


class Refused(Transfer):
  def raise_for_status(self):
    raise aiohttp.ClientResponseError(None, (), status=403)


def test_map_is_installed_once_and_a_refusing_server_is_tried_again(tmp_path):
  source = tmp_path / 'source'
  sample(source)

  async def run(app, store, until):
    task = asyncio.create_task(keep_installed(store, app, first=.001, retry=.001))
    for _ in range(500):
      await asyncio.sleep(.002)
      if until():
        break
    await asyncio.sleep(.02)
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
      await task

  refused, store = Refused(b''), OfflineMap(tmp_path / 'maps')
  asyncio.run(run({'http': refused, 'params': Params()}, store, lambda: refused.requests > 2))
  assert refused.requests > 2 and store.stage == 'unavailable' and store.installed is None

  transfer, store = Transfer(source.read_bytes()), OfflineMap(tmp_path / 'maps')
  asyncio.run(run({'http': transfer, 'params': Params()}, store, lambda: store.installed))
  assert transfer.requests == 1 and store.installed['country'] == 'taiwan'

  metered, store = Transfer(source.read_bytes()), OfflineMap(tmp_path / 'other')
  asyncio.run(run({'http': metered, 'params': Params(NetworkMetered=True)}, store, lambda: False))
  assert metered.requests == 0
