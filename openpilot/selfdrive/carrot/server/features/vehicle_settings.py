"""Saved vehicles for the web home and the cockpit app: list, save, rename, load and remove. See common/vehicle_settings.py."""
import asyncio

from aiohttp import web

from openpilot.common import vehicle_settings as store
from .intro.reconfigure import LOCK, SetupError
from .vehicle import apply_change

ACTIONS = {'save': {'name'}, 'rename': {'id', 'name'}, 'load': {'id'}, 'remove': {'id'}, 'auto': {'on'}}


def write(params, body, guard, _record):
  if not isinstance(body, dict) or body.get('action') not in ACTIONS or set(body) - {'action'} != ACTIONS[body['action']] or \
     any(type(value) is not (bool if key == 'on' else str) for key, value in body.items()):
    raise SetupError('invalid_selection')
  try:
    with LOCK:
      guard()
      store.act(params, body['action'], ident=body.get('id', ''), name=body.get('name', ''), on=body.get('on', False))
    return True
  except store.VehicleSettingsError as exc:
    raise SetupError(exc.code) from exc
  except OSError as exc:
    raise SetupError('write_failed') from exc


def listing(params):
  return {**store.summary(params), 'offroad': params.get_bool('IsOffroad') and not params.get_bool('IsOnroad')}


async def api_list(_request):
  from ..services import params
  if not params.HAS_PARAMS or params.Params is None:
    return web.json_response({'ok': False, 'error': 'params_unavailable'}, status=503)
  try:
    value = await asyncio.to_thread(lambda: listing(params.Params()))
  except Exception:
    return web.json_response({'ok': False, 'error': 'vehicle_unavailable'}, status=503)
  return web.json_response({'ok': True, **value}, headers={'Cache-Control': 'no-store'})


async def api_change(request):
  return await apply_change(request, write)


def register(app: web.Application) -> None:
  app.router.add_get('/api/vehicle/settings', api_list)
  app.router.add_post('/api/vehicle/settings', api_change)
