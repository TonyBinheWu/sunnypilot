"""Asks for the test of the cluster's icons, see selfdrive/car/cluster_icon_test.py. The car's process decides."""
import asyncio
import time

from aiohttp import web

from openpilot.selfdrive.car.cluster_icon_test import ACCEPT, CODES, ROOT
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page


def unavailable(params):
  data = (params.get('CarParams') or params.get('CarParamsPersistent')) if params is not None else None
  if not data:
    return 'unknown'
  from openpilot.cereal import car
  with car.CarParams.from_bytes(data) as cp:
    if cp.carFingerprint != 'KIA_EV6' or cp.passive:
      return 'car'
  return 'offroad' if params.get_bool('IsOffroad') else None


def last(now):
  value = read_json(ROOT / 'state.json', {})
  if not isinstance(value, dict) or type(value.get('stamp')) is not float or not 0 <= now - value['stamp'] < 600:
    return None
  value['running'] = value.get('running') is True and now - value['stamp'] < 1
  return value


async def api_state(request):
  value = {'ok': True, 'unavailable': unavailable(request.app.get('params')), 'last': last(time.monotonic())}
  return web.json_response(value, headers={'Cache-Control': 'no-store'})


async def api_ask(request):
  """codes: what to show one after the other, none to stop."""
  require_own_page(request)
  try:
    codes = (await request.json())['codes']
    if type(codes) is not list or len(codes) > len(CODES) or any(type(c) is not int or c not in CODES for c in codes):
      raise ValueError
  except (ValueError, KeyError, TypeError):
    return web.json_response({'ok': False, 'error': 'unknown'}, status=400)
  reason = unavailable(request.app.get('params'))
  if reason and codes:
    return web.json_response({'ok': False, 'error': reason}, status=409)
  stamp = time.monotonic()
  atomic_json(ROOT / 'request.json', {'stamp': stamp, 'codes': codes})
  for _ in range(round(ACCEPT / .05) + 2):
    await asyncio.sleep(.05)
    state = last(time.monotonic())
    if state is not None and state.get('request') == stamp:
      return web.json_response({'ok': True, 'last': state})
  return web.json_response({'ok': False, 'error': 'no_answer'}, status=503)


def register(app):
  app.router.add_get('/api/hyundai/icon-test', api_state)
  app.router.add_post('/api/hyundai/icon-test', api_ask)
