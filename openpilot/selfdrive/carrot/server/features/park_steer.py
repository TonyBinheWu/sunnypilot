"""The tests for parking of the cockpit page, see park_steer.py and park_hold.py in selfdrive/car. Only asks, the car's process decides."""
import asyncio
import time

from aiohttp import web

from openpilot.selfdrive.car import park_hold
from openpilot.selfdrive.car.park_steer import ACCEPT, ROOT, available
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page

PARAM = 'CanfdParkSteer'


def unavailable(params, *switches):
  """Why there is no test now. 'car' for cars that have none at all."""
  data = params.get('CarParams') or params.get('CarParamsPersistent') if params is not None else None
  if not data:
    return 'unknown'
  from openpilot.cereal import car
  with car.CarParams.from_bytes(data) as cp:
    if cp.carFingerprint != 'KIA_EV6':
      return 'car'
    ready = available(cp)
  if not any(params.get_bool(name) for name in (PARAM, *switches)):
    return 'off'
  if not params.get_bool('CanfdBlinkerKick') or params.get_int('CanfdBlinkerKickMode') != 1:
    return 'piggyback'
  if params.get_bool('IsOffroad') or params.get_bool('ForceOffroadObserver'):
    return 'offroad'
  return None if ready else 'restart'


def last(now, root=None):
  value = read_json((root or ROOT) / 'state.json', {})
  if not isinstance(value, dict) or type(value.get('stamp')) is not float or not 0 <= now - value['stamp'] < 600:
    return None
  value['running'] = value.get('running') is True and now - value['stamp'] < 1
  return value


def missing(request):
  # Who may move the car by phone may test for it as well, the Panda allows both with either switch
  return unavailable(request.app.get('params'), *(('PhoneParkMove',) if request.path.endswith('/hold-test') else ()))


def folder(request):
  return park_hold.ROOT if request.path.endswith('/hold-test') else ROOT


async def api_state(request):
  return web.json_response({'ok': True, 'unavailable': missing(request), 'last': last(time.monotonic(), folder(request))},
                           headers={'Cache-Control': 'no-store'})


async def api_ask(request):
  require_own_page(request)
  try:
    action = (await request.json())['action']
    if action not in ('start', 'stop'):
      raise ValueError
  except (ValueError, KeyError, TypeError):
    return web.json_response({'ok': False, 'error': 'unknown'}, status=400)
  reason = missing(request)
  if reason and action == 'start':
    return web.json_response({'ok': False, 'error': reason}, status=409)
  stamp = time.monotonic()
  atomic_json(folder(request) / 'request.json', {'stamp': stamp, 'action': action})
  for _ in range(round(ACCEPT / .05) + 2):
    await asyncio.sleep(.05)
    state = last(time.monotonic(), folder(request))
    if state is not None and state.get('request') == stamp:
      return web.json_response({'ok': True, 'last': state})
  return web.json_response({'ok': False, 'error': 'no_answer_device'}, status=503)


def register(app):
  for path in ('/api/parking/steer-test', '/api/parking/hold-test'):
    app.router.add_get(path, api_state)
    app.router.add_post(path, api_ask)
