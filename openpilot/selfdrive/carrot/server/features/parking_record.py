"""Start, mark and end a recording of the car's own parking assistant. See openpilot/selfdrive/carrot/parking_record.py."""
import asyncio
import json
from urllib.parse import urlsplit

from aiohttp import web

from openpilot.selfdrive.carrot import parking_record as record

LOCK = asyncio.Lock()
KEEP = 'user.preserve', b'1'


class Refused(Exception):
  pass


def place(params):
  from openpilot.system.hardware.hw import Paths
  route = params.get('CurrentRoute') or ''
  route = route.decode() if isinstance(route, bytes) else route
  root = Paths.log_root()
  return root, route, record.newest_segment(root, route)


def keep(root, route, segment):
  """The automatic clean-up deletes these last."""
  import os
  try:
    os.setxattr(os.path.join(root, f'{route}--{segment}'), *KEEP)
  except (OSError, AttributeError):
    pass


def view(params, now):
  plan, state = record.read(record.PLAN), record.read(record.STATE)
  active = record.running(plan, now)
  stamp = state.get('stamp')
  fresh = active and type(stamp) in (int, float) and 0 <= now - stamp < record.STATE_AGE
  if active:
    root, route, segment = place(params)
    if segment is not None and route == plan.get('route') and segment != plan.get('last'):
      plan['last'] = segment
      record.write(record.PLAN, plan)
      keep(root, route, segment)
  return {'ok': True, 'active': active, 'onroad': params.get_bool('IsOnroad'), 'logging': fresh, 'pictures': state.get('pictures', 0) if fresh else 0,
          'speed': state.get('speed') if fresh else None, 'gear': state.get('gear', '') if fresh else '',
          'seconds': round(now - plan['start']) if active else 0, 'route': plan.get('route', ''), 'first': plan.get('first'), 'last': plan.get('last'),
          'marks': plan.get('marks', [])}


def change(params, body, now):
  action = body.get('action') if isinstance(body, dict) else None
  plan = record.read(record.PLAN)
  active = record.running(plan, now)
  if action == 'start':
    if active:
      raise Refused('already_running')
    root, route, segment = place(params)
    if not params.get_bool('IsOnroad') or segment is None:
      raise Refused('car_off')
    plan = {'start': now, 'route': route, 'first': segment, 'last': segment, 'marks': []}
    keep(root, route, segment)
  elif not active:
    raise Refused('not_running')
  elif action == 'end':
    plan['end'] = now
  elif action == 'mark':
    step, result = body.get('step'), body.get('result')
    if step not in record.STEPS or result not in record.RESULTS or len(plan['marks']) >= 200:
      raise Refused('invalid')
    plan['marks'].append({'t': round(now, 2), 'step': step, 'result': result})
  else:
    raise Refused('invalid')
  record.write(record.PLAN, plan)


async def api(request):
  from ..services import params
  if not params.HAS_PARAMS or params.Params is None:
    return web.json_response({'ok': False, 'error': 'params_unavailable'}, status=503)
  store = params.Params()
  async with LOCK:
    if request.method == 'POST':
      origin = request.headers.get('Origin')
      if (origin and urlsplit(origin).netloc != request.host) or request.headers.get('Sec-Fetch-Site') == 'cross-site':
        return web.json_response({'ok': False, 'error': 'same_origin_required'}, status=403)
      if request.content_type != 'application/json' or (request.content_length or 0) > 1024:
        return web.json_response({'ok': False, 'error': 'invalid'}, status=400)
      try:
        change(store, await request.json(), record.clock())
      except (Refused, json.JSONDecodeError) as exc:
        return web.json_response({'ok': False, 'error': str(exc) if isinstance(exc, Refused) else 'invalid'}, status=409)
      except OSError:
        return web.json_response({'ok': False, 'error': 'write_failed'}, status=503)
    return web.json_response(await asyncio.to_thread(view, store, record.clock()), headers={'Cache-Control': 'no-store'})


def register(app):
  app.router.add_get('/api/parking_record', api)
  app.router.add_post('/api/parking_record', api)
