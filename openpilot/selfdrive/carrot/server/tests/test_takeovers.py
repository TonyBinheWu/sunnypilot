import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import takeovers as feature
from openpilot.selfdrive.carrot.server.features.dashcam import catalog
from openpilot.selfdrive.navigation import takeovers


def test_list_and_answers(tmp_path, monkeypatch):
  monkeypatch.setattr(catalog, 'DASHCAM_ROOT', str(tmp_path / 'realdata'))
  events, given = tmp_path / 'e.jsonl', tmp_path / 'r.json'
  monkeypatch.setattr(takeovers.rows, '__defaults__', (events,))
  monkeypatch.setattr(takeovers.answers, '__defaults__', (given,))
  monkeypatch.setattr(takeovers.answer, '__defaults__', (given, events))
  for name in ('r--1', 'r--2'):
    (tmp_path / 'realdata' / name).mkdir(parents=True)
  (tmp_path / 'realdata/r--2/rlog.lock').touch()
  for number, segment in enumerate(('r--1', 'r--2', 'r--3', '../r--1', '')):
    takeovers.append({'id': str(1799000000000 + number), 'time': 5., 'what': 'steer', 'speed': 60, 'angle': 3, 'seconds': 1., 'at': 20,
                      'segment': segment, 'more': 1}, events)

  async def run():
    app = web.Application()
    feature.register(app)
    async with TestClient(TestServer(app)) as client:
      rows = (await (await client.get('/api/takeovers')).json())['rows']
      assert [row['segment'] for row in rows] == ['', '', '', '', 'r--1'] and 'more' not in rows[0] and rows[0]['reason'] is None
      assert (await client.post('/api/takeovers', json={'id': '1799000000000', 'reason': 'lane'})).status == 200
      for bad in ({'id': '1', 'reason': 'lane'},
                  {'id': '1799000000000', 'reason': 'x'}, {'id': 1799000000000, 'reason': 'lane'}, {}, [], {'id': '1799000000000'}):
        assert (await client.post('/api/takeovers', json=bad)).status == 400
      assert (await client.post('/api/takeovers', data='x')).status == 400
      assert (await (await client.get('/api/takeovers')).json())['rows'][-1]['reason'] == 'lane'
  asyncio.run(run())
