import asyncio
import datetime

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import cab
from openpilot.selfdrive.carrot.server.services import vehicle_info as vi


@pytest.fixture
def drivers(tmp_path):
  return cab.Drivers(tmp_path / 'd.json')


def test_drivers_keep_their_layout(drivers):
  a = drivers.change({'action': 'add', 'name': '  Tony  Wu ', 'layout': {'accent': 'teal'}})
  b = drivers.change({'action': 'add', 'name': '家人', 'layout': {}})
  assert a['name'] == 'Tony Wu' and a['id'] != b['id']
  drivers.change({'action': 'layout', 'id': a['id'], 'layout': {'accent': 'red'}})
  drivers.change({'action': 'rename', 'id': b['id'], 'name': 'B'})
  assert [(r['name'], r['layout']) for r in cab.Drivers(drivers.path).read()] == [('Tony Wu', {'accent': 'red'}), ('B', {})]
  drivers.change({'action': 'remove', 'id': a['id']})
  assert [r['name'] for r in drivers.read()] == ['B']


@pytest.mark.parametrize('body,error', [
  ({'action': 'add', 'name': ' ', 'layout': {}}, ValueError), ({'action': 'add', 'name': 'x', 'layout': []}, ValueError),
  ({'action': 'add', 'name': 'x', 'layout': {'a': 'b' * cab.MAX_LAYOUT}}, ValueError), ({'action': 'rename', 'id': '../x', 'name': 'x'}, LookupError),
  ({}, LookupError)])
def test_wrong_requests_change_nothing(drivers, body, error):
  with pytest.raises(error):
    drivers.change(body)
  assert not drivers.path.exists()


def test_number_of_drivers_is_limited_and_a_damaged_file_is_empty(drivers):
  for i in range(cab.MAX_DRIVERS):
    drivers.change({'action': 'add', 'name': str(i), 'layout': {}})
  with pytest.raises(ValueError, match='full'):
    drivers.change({'action': 'add', 'name': 'x', 'layout': {}})
  for text in ('', '[]', '{"drivers": 3}', '{"drivers": [{"id": "../../x", "name": "a", "layout": {}}, 5]}'):
    drivers.path.write_text(text)
    assert drivers.read() == []


def test_parked_place_is_off_until_asked_for_and_deleted_when_turned_off(tmp_path):
  here = [(25.0418001234, 121.5)]
  place = cab.ParkedPlace(tmp_path / 'p.json', lambda: here[0], lambda: cab.CLOCK_SET + 5)
  place.parked()
  assert not place.path.exists() and place.read() == {'on': False, 'place': None}
  assert place.turn(True) == {'on': True, 'place': None}
  place.parked()
  assert place.read()['place'] == {'latitude': 25.0418, 'longitude': 121.5, 'time': cab.CLOCK_SET + 5}
  here[0] = None                   # parked underground: the last known place stays
  place.parked()
  assert place.read()['place']['latitude'] == 25.0418
  place.turn(True)
  assert place.read()['place'] is not None
  assert place.turn(False) == {'on': False, 'place': None} and not place.path.exists()


def test_api(tmp_path, monkeypatch):
  monkeypatch.setattr(cab, 'CARROT_DATA_DIR', str(tmp_path))

  async def run():
    app = web.Application()
    app['vehicle_info'] = vi.VehicleInfo(tmp_path / 'v.json')
    cab.register(app)
    async with TestClient(TestServer(app)) as client:
      value = await (await client.post('/api/cab/drivers', json={'action': 'add', 'name': 'A', 'layout': {}})).json()
      assert value['ok'] and value['drivers'][0]['id'] == value['driver']['id']
      assert (await client.post('/api/cab/drivers', json={'action': 'remove', 'id': 'x'})).status == 404
      assert (await client.post('/api/cab/drivers', json=[1])).status == 400
      # a page of another site can only send plain text without asking
      assert (await client.post('/api/cab/parked', data='{"on": true}', headers={'Content-Type': 'text/plain'})).status == 415
      assert (await client.post('/api/cab/parked', json={'on': 'yes'})).status == 400
      assert (await (await client.post('/api/cab/parked', json={'on': True})).json())['on'] is True
      assert (await (await client.get('/api/cab/parked')).json()) == {'ok': True, 'on': True, 'place': None}
  asyncio.run(run())


def test_days_and_weeks(tmp_path):
  day = [datetime.date(2026, 12, 20)]  # a Sunday
  path = tmp_path / 'd.json'
  log = vi.DistanceLog(path, lambda: day[0])
  log.session(1)
  for i in range(101):
    log.add(i / 10, 20., 'both' if i > 50 else None)
  day[0] = datetime.date(2026, 12, 21)
  log.session(2)
  for i in range(41):
    log.add(100 + i / 10, 20., None)   # 80 m is no trip
  log.save()
  log = vi.DistanceLog(path, lambda: day[0])
  assert [d['driven'] for d in log.week()] == [.1, 0, 0, 0, 0, 0, 0]
  sunday = log.week(1)[6]
  assert sunday == {'date': '2026-12-20', 'driven': .2, 'assisted': .1, 'minutes': 0, 'trips': 1}
  log.session(2)                       # restarted server, same trip
  for i in range(41):
    log.add(200 + i / 10, 20., None)
  assert log.days['2026-12-21']['trips'] == 1 and log.snapshot()['week'][0]['trips'] == 1


def test_days_need_a_clock_and_do_not_grow_forever(tmp_path):
  day = [datetime.date(1970, 1, 2)]
  log = vi.DistanceLog(tmp_path / 'd.json', lambda: day[0])
  log.add(0., 20., None)
  log.add(1., 20., None)
  assert log.days == {} and log.trip['driven'] == 20
  for i in range(vi.DAYS + 9):
    day[0] = datetime.date(2026, 1, 1) + datetime.timedelta(days=i)
    log.add(i * 2. + 10, 20., None)
    log.add(i * 2. + 11, 20., None)
  assert len(log.days) == vi.DAYS
  assert vi._days({'x': {}, '2026-01-01': {'driven': 'a'}, '2026-01-02': 3}) == {}


def test_graphics_card_temperature_only_while_it_is_fresh(tmp_path, monkeypatch):
  import json
  from openpilot.selfdrive.modeld import gpu_workload
  monkeypatch.setattr(gpu_workload, 'ROOT', tmp_path)
  monkeypatch.setattr(gpu_workload, 'WATCH', tmp_path / 'view')
  file = tmp_path / 'carrot-gpu-work-primary.json'
  assert cab.graphics_card(100.) is None and (tmp_path / 'view').exists()  # asking starts the measurement
  file.write_text(json.dumps({'at': 95., 'hotspot_c': 71., 'worker_busy': 60}))
  assert cab.graphics_card(100.) == {'temp': 71., 'busy': 60}
  assert cab.graphics_card(120.) is None
  for bad in ('[]', '{', '{"at": 95}', '{"at": 95, "hotspot_c": 900}', '{"at": null, "hotspot_c": 50}'):
    file.write_text(bad)
    assert cab.graphics_card(100.) is None
