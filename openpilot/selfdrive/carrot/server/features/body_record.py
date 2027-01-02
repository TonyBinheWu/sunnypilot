"""The guide of the recording of windows, mirrors, locks and the tailgate. See openpilot/selfdrive/carrot/body_record.py."""
import asyncio
import json
from urllib.parse import urlsplit
import uuid

from aiohttp import web

from openpilot.selfdrive.carrot import body_record as record

LOCK = asyncio.Lock()
EARLIEST = .5  # s, a second tap is not a second movement


class Refused(Exception):
  pass


def heard(plan, now):
  """The state of the recorder, empty while it does not listen to this recording."""
  state = record.read(record.STATE)
  fresh = record.number(state.get('stamp')) and 0 <= now - state['stamp'] < record.STATE_AGE
  return state if fresh and state.get('start') == plan.get('start') and state.get('hears') else {}


def begins(plan, state):
  """When the movement that is asked for may start."""
  return plan['since'] if record.number(plan.get('since')) else state['listen'] + record.QUIET if state else None


def finishing(plan, now):
  """After the end: the last movement is still heard, or the process saves."""
  return plan.get('end') is not None and (record.running(plan, now) or record.unsaved(plan, record.read(record.STATE), now))


def view(params, now):
  plan = record.read(record.PLAN)
  known = record.read(record.FILES / record.RESULTS)
  seen = {'ok': True, 'active': record.running(plan, now) and plan.get('end') is None,
          'onroad': params.get_bool('IsOnroad'), 'items': record.ITEMS, 'times': record.TIMES,
          'saving': finishing(plan, now),
          'results': {item: {k: row.get(k) for k in ('result', 'signals', 'count')} for item, row in known.get('items', {}).items()},
          'file': any(row.get('file') for row in known.get('items', {}).values())}
  if seen['active']:
    state, item = heard(plan, now), plan['items'][plan['at']] if plan['at'] < len(plan['items']) else None
    start = begins(plan, state)
    seen.update(logging=bool(state), parked=state.get('parked') is True, item=item, plan=plan['items'], at=plan['at'],
                done=sum(m['item'] == item for m in plan['marks']), wait=None if start is None else round(max(0., start - now), 1))
  return seen


def change(params, body, now):
  action = body.get('action') if isinstance(body, dict) else None
  plan = record.read(record.PLAN)
  active = record.running(plan, now) and plan.get('end') is None
  if action == 'start':
    items = body.get('items', list(record.ITEMS))
    if active or finishing(plan, now):
      raise Refused('already_running')
    if type(items) is not list or not items or any(type(i) is not str or i not in record.ITEMS for i in items) or len(set(items)) != len(items):
      raise Refused('invalid')
    if not params.get_bool('IsOnroad'):
      raise Refused('car_off')
    plan = {'start': now, 'id': uuid.uuid4().hex[:12], 'items': items, 'at': 0, 'marks': [], 'skipped': [], 'since': None, 'end': None}
  elif not active or plan['at'] >= len(plan['items']):
    raise Refused('not_running')
  elif action == 'end':
    plan['end'] = max([now] + [m['to'] for m in plan['marks']])  # the last movement is heard to its end
  elif action in ('done', 'skip', 'redo'):
    item, state = plan['items'][plan['at']], heard(plan, now)
    start = begins(plan, state)
    if body.get('item') != item:
      raise Refused('invalid')  # a page that shows an older step
    if start is None:
      raise Refused('not_listening')
    again = action == 'redo'
    if action == 'done':
      if now < start + EARLIEST:
        raise Refused('wait')
      if not state.get('parked'):
        raise Refused('not_parked')
      first = min([m['from'] for m in plan['marks'] if m['item'] == item], default=start)
      again = state.get('moved', now) >= first and state['moved'] > state['listen']
    if again or action == 'skip':
      plan['marks'] = [m for m in plan['marks'] if m['item'] != item]
      plan['since'] = max(now, start)
    else:
      plan['since'] = now + record.SETTLE
      plan['marks'].append({'item': item, 'from': start, 'to': plan['since']})
    if action == 'skip':
      plan['skipped'].append(item)
    if action == 'skip' or sum(m['item'] == item for m in plan['marks']) == 2 * record.TIMES:
      plan['at'] += 1
      if plan['at'] == len(plan['items']):
        plan['end'] = max([now] + [m['to'] for m in plan['marks']])
    if again and action == 'done':
      record.write(record.PLAN, plan)
      raise Refused('moved')
  else:
    raise Refused('invalid')
  record.write(record.PLAN, plan)


def collected():
  known = record.read(record.FILES / record.RESULTS)
  names = sorted({row['file'] for row in known.get('items', {}).values() if row.get('file')})
  return {**known, 'recordings': {name: record.read(record.FILES / name) for name in names}} if names else None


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


async def download(request):
  value = await asyncio.to_thread(collected)
  if value is None:
    raise web.HTTPNotFound()
  return web.json_response(value, headers={'Cache-Control': 'no-store', 'Content-Disposition': 'attachment; filename="body-record.json"'})


def register(app):
  app.router.add_get('/api/body_record', api)
  app.router.add_post('/api/body_record', api)
  app.router.add_get('/api/body_record/file', download)
