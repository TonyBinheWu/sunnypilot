"""What the driver chooses before and during a drive: routes to compare, places nearby and on the way, home, work and recent ones.

Everything is calculated on the device. navd drives the chosen route; this router only answers the page and ends when it is idle.
"""
import asyncio
import json
import time

from aiohttp import web

from openpilot.selfdrive.navd.offline_route import BESIDE, MAX_STOPS, OfflineRouter
from openpilot.selfdrive.navigation import places
from openpilot.selfdrive.navigation.preview import VIEW_PATH
from ..config import CARROT_NAVIGATION_PLACES_PATH
from ..services.navigation_places import NavigationPlaces

SAVED = web.AppKey('navigation_places', NavigationPlaces)
NO_STORE = {'Cache-Control': 'no-store'}
LONGEST_DETOUR = 15 * 60  # s
BESIDE_ROUTE = {'charge': 1500., 'fuel': 800., 'rest': 800.}  # m, there are fewer of them


def answer(value, status=200):
  return web.json_response(value, status=status, headers=NO_STORE)


def no_data():
  return answer({'error': 'Download the navigation data first.', 'code': 'no_data'}, 409)


def current_route():
  """[(lat, lon)] of the route from the car on, or None."""
  try:
    view = json.loads(VIEW_PATH.read_text(encoding='utf-8'))
    if not 0 <= time.time() - float(view['generated_at']) < 5. or not view['position']:  # noqa: TID251 - written by another process
      return None
    route = [(float(lat), float(lon)) for lon, lat in view['coordinates']]
    here = float(view['position']['lat']), float(view['position']['lng'])
    if len(route) < 2:
      return None
    _, _, after = places.beyond(route, *here)
    return [here, *route[after:]]
  except (OSError, ValueError, KeyError, TypeError):
    return None


def point_at(route, where):
  """(lon, lat) after so many metres."""
  done = 0.
  for a, b in zip(route, route[1:], strict=False):
    way = places.metres(*a, *b)
    if way and done + way >= where:
      t = max(0., (where - done) / way)
      return [a[1] + (b[1] - a[1]) * t, a[0] + (b[0] - a[0]) * t]
    done += way
  return [route[-1][1], route[-1][0]]


class Planner:
  def __init__(self, router=None):
    self.router, self.lock, self.idle = router or OfflineRouter(), asyncio.Lock(), None

  async def ask(self, question, **values):
    async with self.lock:
      result = await asyncio.to_thread(self.router.ask, question, **values)
    if self.idle is None or self.idle.done():
      self.idle = asyncio.create_task(self.rest())
    return result

  async def rest(self):
    while self.router.process is not None:
      await asyncio.sleep(20)
      async with self.lock:
        self.router.rest()

  async def close(self):
    if self.idle:
      self.idle.cancel()
    self.router.close()


def look(function, *args):
  """A question to the search file, or None without a usable one."""
  path = places.installed()
  if path is None:
    return None
  try:
    engine = places.Places(path)
  except (places.sqlite3.Error, ValueError):
    return None
  try:
    return getattr(engine, function)(*args)
  finally:
    engine.close()


def register(app, destination, position):
  """destination: checks one place. position: where the car is, (lat, lon) or None."""
  app[SAVED] = NavigationPlaces(CARROT_NAVIGATION_PLACES_PATH, destination)
  planner = {}

  async def begin(_app):
    planner['now'] = Planner()
    yield
    await planner['now'].close()
  app.cleanup_ctx.append(begin)

  async def routes(request):
    try:
      body = await request.json()
      end, stops = destination(body['destination']), [destination(s) for s in body.get('stops') or []]
      if len(stops) > MAX_STOPS:
        raise ValueError('too many stops')
    except (ValueError, KeyError, TypeError, OverflowError):
      return answer({'error': 'Invalid destination.'}, 400)
    if not planner['now'].router.available():
      return no_data()
    start = position()
    if start is None:
      return answer({'error': 'The position of the car is not known yet.', 'code': 'no_position'}, 409)
    points = [[start[1], start[0]], *([p['longitude'], p['latitude']] for p in (*stops, end))]
    found = await planner['now'].ask('choices', points=points)
    if not found:
      return answer({'error': 'No route found.', 'code': 'no_route'}, 404)
    return answer({'routes': found, 'start': {'latitude': start[0], 'longitude': start[1]}})

  async def nearby(request):
    kind = request.query.get('kind')
    if kind not in places.CATEGORIES:
      return answer({'error': 'Unknown kind of place.'}, 400)
    if request.query.get('along') == '1':
      route = await asyncio.to_thread(current_route)
      if route is None:
        return answer({'error': 'There is no route.', 'code': 'no_route'}, 409)
      rows = await asyncio.to_thread(look, 'along', kind, route, 8, BESIDE_ROUTE.get(kind, 350.))
      if rows is None:
        return no_data()
      tests = [[point_at(route, max(0., r['ahead_m'] - BESIDE)), [r['longitude'], r['latitude']], point_at(route, r['ahead_m'] + BESIDE)] for r in rows]
      extra = await planner['now'].ask('detours', tests=tests) if rows and planner['now'].router.available() else None
      results = [{k: r[k] for k in ('place_name', 'area', 'latitude', 'longitude', 'ahead_m')} | {'extra_s': e} for r, e in zip(rows, extra or [None] * len(rows), strict=True)]
      return answer({'results': [r for r in results if r['extra_s'] is None or r['extra_s'] <= LONGEST_DETOUR]})
    start = position()
    if start is None:
      return answer({'error': 'The position of the car is not known yet.', 'code': 'no_position'}, 409)
    rows = await asyncio.to_thread(look, 'nearby', kind, start)
    return no_data() if rows is None else answer({'results': rows})

  async def saved(request):
    store = request.app[SAVED]
    try:
      if request.method == 'POST':
        if request.headers.get('Sec-Fetch-Site') == 'cross-site':
          raise web.HTTPBadRequest()
        body = await request.json()
        value = store.change(body['action'], body.get('spot'), destination(body['place']) if body.get('place') else None)
      else:
        value = store.read()
    except (ValueError, KeyError, TypeError, AttributeError):
      return answer({'error': 'Invalid place.'}, 400)
    except OSError:
      return answer({'error': 'Saved places are unavailable. Please try again.'}, 503)
    start = position()
    value['start'] = {'latitude': start[0], 'longitude': start[1]} if start else None
    if request.query.get('times') == '1' and planner['now'].router.available() and start:
      known = [value[spot] for spot in ('home', 'work') if value[spot]] + value['recent'][:4]
      way = await planner['now'].ask('times', start=[start[1], start[0]], places=[[p['longitude'], p['latitude']] for p in known]) if known else []
      for place, row in zip(known, way or [None] * len(known), strict=True):
        if row:
          place.update(duration=row[0], distance=row[1])
    return answer(value)

  app.router.add_post('/api/navigation/routes', routes)
  app.router.add_get('/api/navigation/nearby', nearby)
  app.router.add_get('/api/navigation/saved', saved)
  app.router.add_post('/api/navigation/saved', saved)
