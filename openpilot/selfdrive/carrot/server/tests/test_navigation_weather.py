import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import navigation_weather

NOW = 1.8e9


def answer(*where):
  return {'hourly': {'time': [NOW, NOW + 3600], 'temperature_2m': [20.4, 25.6], 'precipitation_probability': [10, None], 'weather_code': [3, 61]}}


def test_one_question_for_an_area_and_the_last_answer_without_a_network():
  asked, now = [], [NOW]

  async def fetch(*where):
    asked.append(where)
    if len(asked) > 1:
      raise OSError
    return answer()
  weather = navigation_weather.Weather(fetch, lambda: now[0])

  async def run():
    assert (await weather.at(25.034, 121.564, NOW))['temperature'] == 20
    assert await weather.at(25.01, 121.58, NOW + 3500) == {'at': NOW + 3600, 'temperature': 26, 'rain': None, 'code': 61}
    assert await weather.at(25.01, 121.58, NOW + 90000) is None and asked == [(25.0, 121.6)]
    now[0] += 1000
    assert (await weather.at(25.0, 121.6, NOW))['code'] == 3 and len(asked) == 2
  asyncio.run(run())


def test_the_route(monkeypatch):
  async def fetch(*where):
    return answer()
  monkeypatch.setattr(navigation_weather.Weather, '_fetch', staticmethod(fetch))

  async def run():
    app = web.Application()
    here = [None]
    navigation_weather.register(app, lambda: here[0])
    async with TestClient(TestServer(app)) as client:
      async def read(query=''):
        response = await client.get('/api/navigation/weather' + query)
        return response.status, await response.json()
      assert await read() == (200, {'weather': None})
      for query in ('?latitude=99&longitude=1', '?latitude=x&longitude=1', '?latitude=25', '?in=-5', '?in=9999999'):
        assert (await read(query))[0] == 400
      assert (await read('?latitude=25&longitude=121'))[0] == 200
  asyncio.run(run())
