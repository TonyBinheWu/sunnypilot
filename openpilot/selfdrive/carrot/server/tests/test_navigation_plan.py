import asyncio
import json
import time

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import navigation, navigation_plan as plan
from openpilot.selfdrive.carrot.server.services.navigation_places import NavigationPlaces
from openpilot.selfdrive.navd import offline_route as r

A, B, C = ({'latitude': 25. + i / 10, 'longitude': 121.5, 'place_name': n} for i, n in enumerate('甲乙丙'))


class Router:
  process = None

  def __init__(self):
    self.asked, self.there, self.answers = [], True, {'choices': [{'style': 'fast'}], 'detours': [120, None, 3000], 'times': [[600, 5000], None]}

  def available(self):
    return self.there

  def ask(self, question, **values):
    self.asked.append((question, values))
    found = self.answers[question]
    return found[:len(values.get('places') or values.get('tests') or found)]

  def close(self):
    pass


@pytest.fixture
def page(tmp_path, monkeypatch):
  router, values = Router(), {}
  monkeypatch.setattr(plan, 'OfflineRouter', lambda: router)
  monkeypatch.setattr(plan, 'CARROT_NAVIGATION_PLACES_PATH', str(tmp_path / 'places.json'))
  monkeypatch.setattr(plan, 'VIEW_PATH', tmp_path / 'view.json')
  monkeypatch.setattr(navigation, 'position', lambda: (25., 121.4))
  monkeypatch.setattr(navigation, 'set_param_value', values.__setitem__)
  monkeypatch.setattr(navigation, 'get_param_value', lambda k, d: values.get(k, d))

  class Memory:
    def __init__(self, _):
      pass

    def get(self, _):
      return None

    def remove(self, _):
      pass
  monkeypatch.setattr(navigation, 'Params', Memory)

  def run(steps):
    async def go():
      app = web.Application()
      navigation.register(app)
      async with TestClient(TestServer(app)) as client:
        async def ask(path, body=None):
          answer = await (client.get(path) if body is None else client.post(path, json=body))
          return answer.status, await answer.json()
        return await steps(ask)
    return asyncio.run(go())
  return run, router, values, tmp_path


def test_routes_to_compare(page):
  run, router, _, _ = page

  async def steps(ask):
    status, value = await ask('/api/navigation/routes', {'destination': A, 'stops': [B]})
    assert status == 200 and value['routes'] == [{'style': 'fast'}]
    assert router.asked == [('choices', {'points': [[121.4, 25.], [121.5, 25.1], [121.5, 25.]]})]
    for bad in ({}, {'destination': {'latitude': 99, 'longitude': 1}}, {'destination': A, 'stops': [B] * 9}, []):
      assert (await ask('/api/navigation/routes', bad))[0] == 400
    router.answers['choices'] = []
    assert (await ask('/api/navigation/routes', {'destination': A}))[1]['code'] == 'no_route'
    router.there = False
    assert (await ask('/api/navigation/routes', {'destination': A}))[1]['code'] == 'no_data'
  run(steps)


def test_the_car_has_to_be_somewhere(page, monkeypatch):
  monkeypatch.setattr(navigation, 'position', lambda: None)

  async def steps(ask):
    assert (await ask('/api/navigation/routes', {'destination': A}))[1]['code'] == 'no_position'
    assert (await ask('/api/navigation/nearby?kind=charge'))[1]['code'] == 'no_position'
  page[0](steps)


def test_the_choice_is_kept_with_the_destination(page):
  run, _, values, _ = page

  async def steps(ask):
    assert (await ask('/api/navigation/destination', {**A, 'route': 'free', 'stops': [B]}))[0] == 200
    saved = json.loads(values['NavDestination'])
    assert saved['route'] == 'free' and saved['stops'] == [B]
    assert (await ask('/api/navigation/destination'))[1]['destination'] == {**A, 'route': 'free', 'stops': [B]}
    assert (await ask('/api/navigation/destination', {**A, 'route': 'other'}))[1]['destination']['route'] == 'fast'
    assert (await ask('/api/navigation/destination', {**A, 'stops': [B] * 6}))[0] == 400
    assert (await ask('/api/navigation/destination', {**C, 'remember': False}))[0] == 200
    assert [p['place_name'] for p in (await ask('/api/navigation/saved'))[1]['recent']] == ['甲']
  run(steps)


def test_home_work_stars_and_recent(page):
  run, _, _, folder = page

  async def steps(ask):
    async def change(**v):
      return await ask('/api/navigation/saved', v)
    await ask('/api/navigation/destination', A)
    await ask('/api/navigation/destination', B)
    await ask('/api/navigation/destination', A)
    status, value = await ask('/api/navigation/saved?times=1')
    assert status == 200 and [p['place_name'] for p in value['recent']] == ['甲', '乙'] and value['home'] is None
    assert value['recent'][0]['duration'] == 600 and value['recent'][0]['distance'] == 5000 and 'duration' not in value['recent'][1]
    assert (await change(action='set', spot='home', place=C))[1]['home'] == C
    await ask('/api/navigation/destination', C)
    assert len((await ask('/api/navigation/saved'))[1]['recent']) == 2   # home has its own button
    assert (await change(action='star', place=B))[1]['stars'] == [B]
    assert (await change(action='star', place=B))[1]['stars'] == [B]
    assert (await change(action='unstar', place=B))[1]['stars'] == []
    assert [p['place_name'] for p in (await change(action='forget', place=A))[1]['recent']] == ['乙']
    assert (await change(action='forget'))[1]['recent'] == []
    assert (await change(action='clear', spot='home'))[1]['home'] is None
    for bad in ({}, {'action': 'set', 'spot': 'moon', 'place': A}, {'action': 'star', 'place': {'latitude': 'x'}}, {'action': 'star'}):
      assert (await ask('/api/navigation/saved', bad))[0] == 400
  run(steps)


def test_a_damaged_file_is_put_aside(tmp_path):
  (tmp_path / 'p.json').write_text('{"recent": 7}')
  store = NavigationPlaces(tmp_path / 'p.json', navigation.destination)
  assert store.read()['recent'] == [] and (tmp_path / 'p.damaged').exists()
  assert store.visited(A)['recent'] == [A]


def test_places_on_the_way_with_the_time_they_cost(page, monkeypatch):
  run, router, _, folder = page
  rows = [{**p, 'area': '區', 'ahead_m': 5000 * (i + 1), 'away_m': 5, 'at': 1} for i, p in enumerate((A, B, C))]
  seen = []
  monkeypatch.setattr(plan, 'look', lambda *a: seen.append(a) or rows)

  async def steps(ask):
    assert (await ask('/api/navigation/nearby?kind=charge&along=1'))[1]['code'] == 'no_route'
    (folder / 'view.json').write_text(json.dumps({'generated_at': time.time(), 'position': {'lat': 25.01, 'lng': 121.5}, 'coordinates': [[121.5, 25.], [121.5, 25.1], [121.5, 25.4]]}))
    status, value = await ask('/api/navigation/nearby?kind=charge&along=1')
    assert status == 200 and [(p['place_name'], p['extra_s']) for p in value['results']] == [('甲', 120), ('乙', None)]
    assert seen[0] == ('along', 'charge', [(25.01, 121.5), (25.1, 121.5), (25.4, 121.5)], 8, 1500.)
    before, place, after = router.asked[-1][1]['tests'][0]
    assert before[1] == pytest.approx(25.01 + 2000 / 111195, abs=1e-5) and after[1] == pytest.approx(25.01 + 8000 / 111195, abs=1e-5) and place == [121.5, 25.]
    assert (await ask('/api/navigation/nearby?kind=charge'))[1]['results'] == rows and seen[-1] == ('nearby', 'charge', (25., 121.4))
    assert (await ask('/api/navigation/nearby?kind=casino'))[0] == 400
    monkeypatch.setattr(plan, 'look', lambda *a: None)
    assert (await ask('/api/navigation/nearby?kind=charge'))[1]['code'] == 'no_data'
  run(steps)


class Actor:
  """Longer for each style, except that one is the same as the first."""
  def __init__(self, lengths):
    self.lengths, self.asked = lengths, []

  def route(self, text):
    q = json.loads(text)
    self.asked.append(q)
    style = next(s for s, o in r.STYLES.items() if o == q['costing_options']['auto'])
    length = self.lengths[style]
    return json.dumps({'trip': {'summary': {'length': length, 'time': length * 60, 'has_toll': style == 'fast'}, 'legs': [{'shape': '_izlhA~rlgdF_{geC~ywl@_kwzCn`{nI', 'maneuvers': [
      {'street_names': ['1', '中山高速公路'], 'length': length * .7, 'highway': True}, {'street_names': ['15'], 'length': length * .25}, {'street_names': ['小路'], 'length': length * .05}]}]}})


def test_each_way_is_shown_once():
  actor = Actor({'fast': 40., 'free': 50., 'short': 50.05})
  found = r.choices(actor, [[121.5, 25.], [121.3, 25.1], [121.2, 25.2]])
  assert [(f['style'], f['distance'], f['duration'], f['toll']) for f in found] == [('fast', 40000, 2400, True), ('free', 50000, 3000, False)]
  assert found[0]['roads'] == [{'kind': 'freeway', 'name': '1'}, {'kind': 'road', 'name': '15'}]
  assert found[0]['coordinates'] == [[-120.2, 38.5], [-120.95, 40.7], [-126.453, 43.252]]
  assert [p['type'] for p in actor.asked[0]['locations']] == ['break', 'via', 'break']


def test_a_long_line_gets_fewer_points():
  import math
  line = [[121 + i / 1000, 25 + math.sin(i / 50) / 50] for i in range(5000)]
  thin = r.thin(line)
  assert 50 < len(thin) <= 500 and thin[0] == line[0] and thin[-1] == line[-1] and r.thin(line[:9]) == line[:9]


def test_questions_that_have_no_answer():
  class Broken:
    def route(self, text):
      raise RuntimeError
  assert r.times(Broken(), [1, 2], [[3, 4]]) == [None] and r.detours(Broken(), [[[1, 2], [3, 4], [5, 6]]]) == [None]
