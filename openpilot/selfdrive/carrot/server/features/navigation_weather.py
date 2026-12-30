"""Weather where the car is or where a drive ends, from Open-Meteo (free, no key). Only a square of about 10 km is asked for."""
import asyncio
import math
import time

from aiohttp import ClientError, ClientSession, ClientTimeout, web

URL = 'https://api.open-meteo.com/v1/forecast'
FRESH, RETRY, MOST = 900., 120., 40


class Weather:
  def __init__(self, fetch=None, clock=time.time):
    self.fetch, self.clock, self.known = fetch or self._fetch, clock, {}

  @staticmethod
  async def _fetch(latitude, longitude):
    params = {'latitude': latitude, 'longitude': longitude, 'hourly': 'temperature_2m,precipitation_probability,weather_code', 'forecast_hours': 48, 'past_hours': 1, 'timeformat': 'unixtime'}
    async with ClientSession(timeout=ClientTimeout(total=6)) as session, session.get(URL, params=params) as response:
      response.raise_for_status()
      return await response.json()

  async def at(self, latitude, longitude, when):
    now, square = self.clock(), (round(latitude, 1), round(longitude, 1))
    since, rows = self.known.get(square, (-math.inf, None))
    if now - since > (FRESH if rows else RETRY):
      try:
        hourly = (await self.fetch(*square))['hourly']
        rows = [{'at': int(at), 'temperature': round(warm), 'rain': rain, 'code': int(code)} for at, warm, rain, code in
                zip(hourly['time'], hourly['temperature_2m'], hourly['precipitation_probability'], hourly['weather_code'], strict=True) if warm is not None and code is not None]
      except (ClientError, TimeoutError, OSError, ValueError, KeyError, TypeError):
        pass  # no network, the last one is still shown while it fits
      if len(self.known) >= MOST:
        self.known.clear()
      self.known[square] = now, rows
    best = min(rows, key=lambda r: abs(r['at'] - when)) if rows else None
    return best if best and abs(best['at'] - when) <= 5400 else None


def register(app, position):
  weather = Weather()

  async def read(request):
    q = request.query
    try:
      where = (float(q['latitude']), float(q['longitude'])) if 'latitude' in q else await asyncio.to_thread(position)
      later = float(q.get('in', 0))
      if where is not None and not (abs(where[0]) <= 85 and abs(where[1]) <= 180) or not 0 <= later <= 172800:
        raise ValueError
    except (ValueError, KeyError):
      return web.json_response({'error': 'Invalid place.'}, status=400)
    value = await weather.at(*where, weather.clock() + later) if where else None
    return web.json_response({'weather': value}, headers={'Cache-Control': 'no-store'})
  app.router.add_get('/api/navigation/weather', read)
