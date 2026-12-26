import asyncio
import json
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace as NS

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import navigation


@pytest.fixture(autouse=True)
def temporary_params(monkeypatch):
  values = {}
  def params(path):
    assert path == '/dev/shm/params'
    return NS(get=values.get, put=values.__setitem__, remove=lambda key: values.pop(key, None))
  monkeypatch.setattr(navigation, 'Params', params)
  return values


def test_destination_lifecycle_and_validation(monkeypatch, temporary_params):
  values = {}
  monkeypatch.setattr(navigation, 'get_param_value', lambda key, default: values.get(key, default))
  monkeypatch.setattr(navigation, 'set_param_value', lambda key, value: values.__setitem__(key, value))

  async def run():
    app = web.Application()
    navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      response = await client.post('/api/navigation/destination', json={'latitude': 37., 'longitude': 127., 'place_name': '<script>name</script>'})
      assert response.status == 200
      saved = json.loads(values['NavDestination'])  # kept when the car is turned off for a break
      assert saved['place_name'] == '<script>name</script>' and abs(saved['time'] - time.time()) < 60 and not temporary_params
      assert response.headers['Cache-Control'] == 'no-store'
      response = await client.get('/api/navigation/destination')
      assert response.headers['Cache-Control'] == 'no-store'
      assert (await response.json())['destination']['latitude'] == 37.
      for payload in ([], {}, {'latitude': 91, 'longitude': 127}, {'latitude': None, 'longitude': 0}):
        assert (await client.post('/api/navigation/destination', json=payload)).status == 400
      assert (await client.get('/api/navigation/search?q=Seoul')).status == 409
      assert (await client.delete('/api/navigation/destination')).status == 200
      assert values['NavDestination'] == ''
      assert not temporary_params
  asyncio.run(run())


def test_navigation_page_is_served():
  async def run():
    app = web.Application()
    navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      response = await client.get('/navigation')
      assert response.status == 200
      assert response.headers['Cache-Control'] == 'no-store'
      assert 'navigator.js?v=' in await response.text()
      # The classic cockpit keeps its page
      assert 'navigation_map.js?v=' in await (await client.get('/navigation?classic=1')).text()
  asyncio.run(run())


def test_favorite_limit_and_stale_id_do_not_overwrite_other_favorites(monkeypatch, tmp_path):
  path = tmp_path / 'favorites.json'
  monkeypatch.setattr(navigation, 'CARROT_NAVIGATION_FAVORITES_PATH', str(path))
  existing = [dict(id=f'{i:032x}', name=f'最愛{i}', place_name='地址', latitude=25., longitude=121.) for i in range(100)]
  path.write_text(json.dumps(existing, ensure_ascii=False), encoding='utf-8')
  async def run():
    app = web.Application(); navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      new = dict(provider='query', name='新最愛', query='地址')
      assert (await client.post('/api/navigation/favorites', json=new)).status == 409
      assert json.loads(path.read_text(encoding='utf-8')) == existing
      assert (await client.put('/api/navigation/favorites/missing', json=new)).status == 404
      assert (await client.delete('/api/navigation/favorites/missing')).status == 404
      assert (await client.put('/api/navigation/favorites/' + existing[0]['id'], json=new)).status == 200
      saved = json.loads(path.read_text(encoding='utf-8'))
      assert len(saved) == 100 and saved[0]['name'] == '新最愛' and saved[1:] == existing[1:]
  asyncio.run(run())


@pytest.mark.parametrize('fresh,reason,ready', [
  (True, 'route', False), (True, 'position', False), (True, 'ready', True), (False, 'ready', False),
])
def test_destination_requires_usable_preview(monkeypatch, fresh, reason, ready):
  monkeypatch.setattr(navigation, 'get_param_value', lambda key, default: default)
  monkeypatch.setattr(navigation, 'preview_fresh', lambda: fresh)
  monkeypatch.setattr(navigation, 'preview_reason', lambda: reason)
  response = asyncio.run(navigation.get_destination(None))
  assert json.loads(response.text)['map_ready'] is ready


@pytest.mark.parametrize('onroad,reason', [(False, 'offroad'), (True, 'waiting')])
def test_missing_preview_explains_service_state(monkeypatch, tmp_path, onroad, reason):
  demand = tmp_path / 'demand'
  monkeypatch.setattr(navigation, 'WEB_DEMAND_PATH', demand)
  monkeypatch.setattr(navigation, 'preview_fresh', lambda: False)
  monkeypatch.setattr(navigation, 'get_param_value', lambda key, default: onroad if key == 'IsOnroad' else default)
  response = asyncio.run(navigation.preview(None))
  assert response.status == 204
  assert response.headers['X-Nav-Map-Status'] == reason
  assert response.headers['Cache-Control'] == 'no-store'
  assert demand.exists()


def test_search_without_data_says_so_and_asks_nobody(monkeypatch):
  monkeypatch.setattr(navigation.places, 'installed', lambda: None)

  async def run():
    app = web.Application()
    navigation.register(app)  # there is no client session for the internet
    async with TestClient(TestServer(app)) as client:
      response = await client.get('/api/navigation/search', params={'q': '臺北測試路１號', 'country': 'tw', 'language': 'zh-Hant'})
      assert response.status == 409 and (await response.json())['code'] == 'no_data'
  asyncio.run(run())


def test_paid_and_invalid_queries_never_read_credentials_or_call_an_upstream(monkeypatch):
  def forbidden(*args): raise AssertionError('credentials/network must not be reached')
  monkeypatch.setattr(navigation, 'get_param_value', forbidden)
  async def run():
    app = web.Application();navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      for params in [{'q':'臺北','permanent':'true'}, {'q':'臺北','permanent':'1'}, {'q':'臺北','country':'bad'}, {'q':'臺北','language':'bad'}, {'q':'x'}]:
        assert (await client.get('/api/navigation/search',params=params)).status == 400
  asyncio.run(run())


def test_favorites_crud_persistence_and_navigation(monkeypatch, tmp_path, temporary_params):
  path = tmp_path / 'favorites.json'
  monkeypatch.setattr(navigation, 'CARROT_NAVIGATION_FAVORITES_PATH', str(path))
  values = {}
  monkeypatch.setattr(navigation, 'set_param_value', values.__setitem__)
  async def run():
    app = web.Application(); navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      assert (await (await client.get('/api/navigation/favorites')).json()) == {'favorites': []}
      place = {'provider':'query', 'name': '家 🏠', 'query':'臺北市測試路', 'latitude':25., 'longitude':121., 'permanent':False}
      response = await client.post('/api/navigation/favorites', json=place)
      assert response.status == 200 and response.headers['Cache-Control'] == 'no-store'
      identifier = (await response.json())['favorites'][0]['id']
      assert not values  # Saving does not start navigation.
      renamed = dict(place, name='公司')
      assert (await client.put('/api/navigation/favorites/' + identifier, json=renamed)).status == 200
      changed = dict(place, name='公司', query='新竹市新地址')
      assert (await client.put('/api/navigation/favorites/' + identifier, json=changed)).status == 200
      assert not values
      assert 'latitude' not in path.read_text() and 'longitude' not in path.read_text() and 'permanent' not in path.read_text()
    # A new application instance reads the same persisted favorite.
    app = web.Application(); navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      saved = (await (await client.get('/api/navigation/favorites')).json())['favorites']
      assert len(saved) == 1 and saved[0]['name'] == '公司' and saved[0]['query'] == '新竹市新地址'
      assert (await client.post('/api/navigation/favorites/' + identifier + '/destination')).status == 409
      assert not values
      response = await client.get('/api/navigation/favorites/' + identifier + '/query')
      assert response.status == 200 and await response.json() == {'query':'新竹市新地址','requires_selection':True}
      assert not values  # Opening a favorite cannot activate navigation.
      assert (await client.post('/api/navigation/destination',json={'latitude':24.,'longitude':120.,'place_name':'新竹市新地址'})).status == 200
      active = json.loads(values['NavDestination'])
      assert active['latitude'] == 24. and active['place_name'] == '新竹市新地址'
      assert (await client.delete('/api/navigation/favorites/' + identifier)).status == 200
      assert json.loads(values['NavDestination']) == active  # Deleting a favorite does not end a drive.
      assert (await client.get('/api/navigation/favorites/' + identifier + '/query')).status == 404
      assert (await client.delete('/api/navigation/destination')).status == 200
      assert values['NavDestination'] == ''
      assert (await (await client.get('/api/navigation/favorites')).json()) == {'favorites': []}
  asyncio.run(run())


def test_favorites_reject_bad_input_and_preserve_file_on_failure(monkeypatch, tmp_path):
  path = tmp_path / 'favorites.json'
  monkeypatch.setattr(navigation, 'CARROT_NAVIGATION_FAVORITES_PATH', str(path))
  async def run():
    app = web.Application(); navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      valid = {'provider':'query','name':'家','query':'測試地址'}
      for updates in ({'name':''}, {'name':'x'*81}, {'query':''}, {'query':'x'}, {'query':'x'*201}, {'query':None}, {'provider':'invalid'}):
        assert (await client.post('/api/navigation/favorites', json=dict(valid, **updates))).status == 400
      assert (await client.post('/api/navigation/favorites', data='{', headers={'Content-Type':'application/json'})).status == 400
      assert not path.exists()
      assert (await client.post('/api/navigation/favorites', json=valid)).status == 200
      original = path.read_bytes()
      monkeypatch.setattr('openpilot.selfdrive.carrot.server.services.navigation_favorites.os.replace',
                          lambda *_: (_ for _ in ()).throw(OSError('disk error')))
      assert (await client.post('/api/navigation/favorites', json=valid)).status == 503
      assert path.read_bytes() == original
      assert list(tmp_path.iterdir()) == [path]
      path.write_text('broken', encoding='utf-8')
      assert (await client.get('/api/navigation/favorites')).status == 503
      assert (await client.post('/api/navigation/favorites', json=valid)).status == 503
      assert path.read_text(encoding='utf-8') == 'broken'
  asyncio.run(run())
