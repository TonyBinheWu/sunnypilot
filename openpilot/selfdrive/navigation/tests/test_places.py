import asyncio
from types import SimpleNamespace as NS

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import navigation
from openpilot.selfdrive.navigation.places import Places, house, installed, normal, pack, split_address, unpack
from tools.osm_navigation.build_places import Country


def address(country, city, district, street, number, lat, lon, **more):
  country.address({'addr:city': city, 'addr:district': district, 'addr:street': street, 'addr:housenumber': number, **more}, lat, lon)


@pytest.fixture(scope='module')
def path(tmp_path_factory):
  country = Country()
  for n in range(1, 40):
    address(country, '臺北市', '大安區', '忠孝東路四段', f'{n}號', 25.0410 + (n % 2) * 2e-4, 121.5430 + n * 1e-4)
  address(country, '臺北市', '大安區', '忠孝東路四段', '100之3號', 25.0412, 121.5530)
  address(country, '臺北市', '大安區', '忠孝東路四段216巷', '27號', 25.0402, 121.5535)
  address(country, '台東縣', '卑南郷', '泰安', '33之16號', 22.8, 121.0)
  for city, lat in (('新北市', 25.02), ('高雄市', 22.62)):
    address(country, city, '中和區' if lat > 24 else '前鎮區', '中山路', '5號', lat, 121.0)
  country.place({'name': '台北車站', 'name:en': 'Taipei Main Station', 'railway': 'station'}, 25.0478, 121.5170)
  country.place({'name': '台北車站地下停車場', 'amenity': 'parking'}, 25.0470, 121.5172)
  for i, lat in enumerate((25.0411, 22.6201)):
    country.place({'name': '全聯福利中心', 'branch': f'{i}店', 'shop': 'supermarket'}, lat, 121.543)
  country.place({'name': '台北車站', 'public_transport': 'platform'}, 25.0479, 121.5171)
  country.place({'name': '日月潭', 'tourism': 'attraction'}, 23.86, 120.91)
  country.place({'name': '日月潭紅茶', 'shop': 'tea'}, 25.047, 121.518)
  country.place({'name': '高鐵左營', 'railway': 'station'}, 22.687, 120.309)
  country.main |= {'忠孝東路四段', '敦化南路一段'}
  country.meeting[7] = {'忠孝東路四段', '敦化南路一段'}
  country.nodes[7] = 25.0413, 121.5490
  for i in range(30):   # a road to the north with something beside it
    country.stop({'amenity': 'parking'}, 25.05 + i * .005, 121.5432)
  country.stop({'amenity': 'charging_station', 'operator': '電'}, 25.0600, 121.5431)
  country.stop({'amenity': 'charging_station'}, 25.0601, 121.5431)
  for other in ({'brand': 'Gogoro'}, {'name': 'GoStation'}, {'name': 'ionex 換電站'}, {'name': '手機充電站'}, {'motorcar': 'no'}, {'bicycle': 'yes'}):  # not for cars
    country.stop({'amenity': 'charging_station', **other}, 25.0650, 121.5431)
  country.stop({'amenity': 'charging_station', 'name': '遠', 'scooter': 'yes', 'motorcar': 'yes'}, 25.0700, 121.6000)
  country.stop({'amenity': 'parking', 'access': 'private', 'name': '住戶'}, 25.0500, 121.5431)
  country.stop({'highway': 'services', 'name': '計程車服務站'}, 25.0500, 121.5431)
  country.stop({'shop': 'convenience', 'name': '小七', 'branch': '忠孝'}, 25.0410, 121.5431)
  country.stop({'amenity': 'restaurant', 'name': '牛肉麵'}, 25.0412, 121.5431)
  country.stop({'amenity': 'fast_food', 'name': '便當'}, 25.0420, 121.5431)
  country.stop({'amenity': 'restaurant'}, 25.0411, 121.5431)  # nobody finds a place without a name
  country.stop({'amenity': 'cafe', 'name': '咖啡'}, 25.0413, 121.5431)
  target = tmp_path_factory.mktemp('routing') / 'taiwan.places'
  country.write(str(target))
  return target


@pytest.fixture
def places(path):
  engine = Places(path)
  yield engine
  engine.close()


@pytest.mark.parametrize('text, expected', [
  ('台北市大安區忠孝東路四段216巷27號', ('台北市', '大安區', '忠孝東路4段216巷', (27, 0))),
  ('106 臺北市大安區建安里5鄰忠孝東路4段100-3號5樓', ('台北市', '大安區', '忠孝東路4段', (100, 3))),
  ('忠孝東路四段100號之3', ('', '', '忠孝東路4段', (100, 3))),
  ('忠孝東路四段65號之2二樓', ('', '', '忠孝東路4段', (65, 2))),
  ('中山路 5', ('', '', '中山路', (5, 0))),
  ('台東縣卑南鄉泰安33之16號', ('台東縣', '卑南鄉', '泰安', (33, 16))),
  ('嘉義縣民雄鄉東興村7鄰葉子寮55號', ('嘉義縣', '民雄鄉', '葉子寮', (55, 0))),
  ('333023桃園市龜山區新路里40鄰明德路20號十樓', ('桃園市', '龜山區', '明德路', (20, 0))),
  ('桃園市平鎮區中山路5號', ('桃園市', '平鎮區', '中山路', (5, 0))),
  ('台南市新市區潭頂467號', ('台南市', '新市區', '潭頂', (467, 0))),
  ('敦化南路一段', ('', '', '敦化南路1段', None)),
  ('台北101', ('', '', '台北101', None)),
])
def test_addresses_are_read_as_people_write_them(text, expected):
  assert split_address(text) == expected


def test_section_numbers_only():
  assert normal('忠孝東路二十一段') == '忠孝東路21段' and normal('三民路 八德') == '三民路八德' and normal('臺中１號') == '台中1號'


def test_numbers_survive_packing():
  numbers = {(1, 0): (25.00001, 121.5), (100, 3): (24.9, 121.61)}
  for key, value in unpack(pack(numbers, 25., 121.5), 25., 121.5).items():
    assert value == pytest.approx(numbers[key], abs=1e-5)
  assert [house(numbers, n) for n in ((100, 3), (3, 0), (60, 0))] == [(100, 3), (1, 0), None]


def test_one_exact_address_stands_alone(places):
  row, = places.search('台北市大安區忠孝東路四段216巷27號')
  assert (row['feature_type'], row['match_confidence'], row['accuracy']) == ('address', 'exact', 'rooftop')
  assert row['place_name'] == '臺北市大安區忠孝東路四段216巷27號' and row['latitude'] == pytest.approx(25.0402, abs=2e-5)
  assert not any(k.startswith('_') for k in row)


def test_a_missing_number_is_never_called_exact(places):
  row = places.search('忠孝東路四段45號')[0]
  assert row['accuracy'] == 'approximate' and row['match_confidence'] == 'medium' and row['place_name'].endswith('39號')


def test_a_flat_is_found_by_its_house_and_a_village_may_be_named(places):
  assert places.search('高雄市前鎮區中山路5號之2')[0]['match_confidence'] == 'exact'
  assert places.search('台東縣卑南鄉溫泉村泰安33之16號')[0]['match_confidence'] == 'exact'


def test_the_same_address_in_two_towns_is_offered_closest_first(places):
  assert [r['place_name'][:3] for r in places.search('中山路5號', near=(22.6, 121.))] == ['高雄市', '新北市']
  assert [r['place_name'][:3] for r in places.search('中山路5號', near=(25., 121.))] == ['新北市', '高雄市']


def test_places_by_name_part_and_english(places):
  assert places.search('台北車站')[0]['place_name'].startswith('台北車站，') and places.search('臺北車站')[0]['match_confidence'] == 'exact'
  assert places.search('taipei main')[0]['place_name'].startswith('台北車站')
  assert '1店' in places.search('全聯', near=(22.6, 121.5))[0]['place_name']
  assert '0店' in places.search('全聯 大安區')[0]['place_name']
  assert places.search('不存在的地方') == [] and places.search('%_') == [] and places.search("'; DROP TABLE place") == []


def test_a_name_of_its_own_wins_over_a_closer_shop(places):
  assert [r['place_name'].split('，')[0] for r in places.search('日月潭', near=(25.047, 121.517))] == ['日月潭', '日月潭紅茶']


@pytest.mark.parametrize('query', ['左營高鐵站', '高鐵左營站', '左營 高鐵'])
def test_words_in_another_order(places, query):
  assert places.search(query)[0]['place_name'].startswith('高鐵左營站')


@pytest.mark.parametrize('query', ['忠孝東路敦化南路口', '忠孝東路四段與敦化南路一段', '敦化南路/忠孝東路', '台北市敦化南路一段忠孝東路四段口'])
def test_crossings_in_either_order(places, query):
  row = places.search(query)[0]
  assert row['feature_type'] == 'intersection' and row['longitude'] == 121.549


def test_the_page_searches_without_key_or_network(path, monkeypatch):
  values = {}
  monkeypatch.setattr(navigation, 'Params', lambda _: NS(get=lambda key: {'latitude': 22.6, 'longitude': 121.} if key == 'LastGPSPosition' else None))
  monkeypatch.setattr(navigation, 'get_param_value', lambda key, default: values.get(key, default))
  monkeypatch.setattr(navigation.places, 'installed', lambda: path)

  async def run():
    app = web.Application()
    navigation.register(app)
    async with TestClient(TestServer(app)) as client:
      async def ask(query):
        response = await client.get('/api/navigation/search', params={'q': query, 'country': 'tw', 'language': 'zh-Hant'})
        assert response.status == 200
        return await response.json()
      found = await ask('中山路5號')
      assert found['source'] == 'offline' and found['results'][0]['place_name'].startswith('高雄市') and found['results'][0]['distance_m'] < 3000
      assert (await ask('不存在的地方'))['results'] == []
      assert (await ask('忠孝東路四段45號'))['results'][0]['accuracy'] == 'approximate'
      assert (await (await client.get('/api/navigation/config')).json())['search'] == 'offline'
      path.with_name('broken.places').write_bytes(b'nothing')
      monkeypatch.setattr(navigation.places, 'installed', lambda: path.with_name('broken.places'))
      response = await client.get('/api/navigation/search', params={'q': '台北車站'})
      assert response.status == 409 and (await response.json())['code'] == 'no_data'
  asyncio.run(run())


def test_nothing_installed(tmp_path):
  assert installed(tmp_path) is None and installed(tmp_path / 'missing') is None


def test_places_nearby_by_kind(places):
  rows = places.nearby('parking', (25.0501, 121.5430), 3)
  assert [r['distance_m'] for r in rows] == sorted(r['distance_m'] for r in rows) and len(rows) == 3 and rows[0]['place_name'] == '停車場'
  assert [r['place_name'] for r in places.nearby('charge', (25.05, 121.543))] == ['充電站', '遠']  # one of two within some metres
  assert places.nearby('shop', (25.05, 121.543))[0]['place_name'] == '小七 忠孝' and places.nearby('rest', (25.05, 121.543)) == []


def test_places_on_the_way(places):
  route = [(25.04, 121.543), (25.09, 121.543), (25.2, 121.543)]
  rows = places.along('charge', route)
  assert [r['place_name'] for r in rows] == ['充電站'] and rows[0]['ahead_m'] == pytest.approx(2236, abs=30)
  rows = places.along('parking', route)
  assert len(rows) == 8 and [r['ahead_m'] for r in rows] == sorted(r['ahead_m'] for r in rows)
  assert rows[0]['ahead_m'] < 1200 and rows[-1]['ahead_m'] > 13000
  assert places.along('charge', route[::-1])[0]['ahead_m'] > 15000 and places.along('charge', [(25.08, 121.543), (25.2, 121.543)]) == []


def test_food_nearby(places):
  assert [r['place_name'] for r in places.nearby('food', (25.0410, 121.5431))] == ['牛肉麵', '便當']
  assert [r['place_name'] for r in places.nearby('cafe', (25.0410, 121.5431))] == ['咖啡']
