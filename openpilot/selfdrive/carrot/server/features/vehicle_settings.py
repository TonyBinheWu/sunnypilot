"""Saved vehicles for the web home, the cockpit app and the device: list, save, rename, load and remove. The change itself happens at the
start of a drive, see common/vehicle_settings.py."""
import asyncio

from aiohttp import web

from openpilot.common import vehicle_settings as store
from .intro.reconfigure import LOCK, SetupError
from .vehicle import apply_change

ACTIONS = {'save': {'name'}, 'rename': {'id', 'name'}, 'load': {'id'}, 'remove': {'id'}, 'auto': {'on'}}


def present_car(params):
  """(messages, platform, VIN) of the car recognized since the device was started, or None."""
  seen = store.saved_messages(store.plain(params.get('FingerPrints')))
  raw = params.get('CarParamsPersistent')
  if len(seen) < store.ENOUGH or not raw:
    return None
  from openpilot.cereal import car
  with car.CarParams.from_bytes(raw) as cp:
    return None if cp.brand in ('', 'mock') else (seen, str(cp.carFingerprint), str(cp.carVin))


def summary(params):
  state = store.read()
  present = present_car(params)
  ident = store.recognize(state['vehicles'], state['active'], present[0], present[2])[0] if present else None
  return {'auto': state['auto'], 'active': state['active'], 'present': {'platform': present[1], 'saved': ident is not None} if present else None,
          'limit': store.MAX_VEHICLES, 'vehicles': [{k: v[k] for k in ('id', 'name', 'platform', 'new', 'used')} for v in state['vehicles']]}


def change(params, body, guard, _record):
  if not isinstance(body, dict) or body.get('action') not in ACTIONS or set(body) - {'action'} != ACTIONS[body['action']]:
    raise SetupError('invalid_selection')
  if any(type(value) is not (bool if key == 'on' else str) for key, value in body.items()):
    raise SetupError('invalid_selection')
  action, name = body['action'], ' '.join(body.get('name', '').split())
  if 'name' in body and not name:
    raise SetupError('name_required')
  with LOCK:
    guard()  # parked: the start of a drive writes the same file
    state = store.read()
    if action == 'auto':
      state['auto'] = body['on']
    elif action == 'save':
      present = present_car(params)
      if present is None:
        raise SetupError('vehicle_unavailable')
      if store.recognize(state['vehicles'], state['active'], present[0], present[2])[0]:
        raise SetupError('already_saved')
      state['active'] = store.add(params, state, name, *present)['id']
    else:
      vehicle = store.find(state, body['id'])
      if vehicle is None:
        raise SetupError('vehicle_missing')
      if action == 'rename':
        vehicle.update(name=name[:store.MAX_NAME], new=False)
      elif action == 'load':
        store.switch(params, state, body['id'])
        return True
      else:
        state['vehicles'].remove(vehicle)
        state['active'] = None if state['active'] == body['id'] else state['active']
    store.write(state)
  return True


def write(params, body, guard, record):
  try:
    return change(params, body, guard, record)
  except store.VehicleSettingsError as exc:
    raise SetupError(exc.code) from exc
  except OSError as exc:
    raise SetupError('write_failed') from exc


async def api_list(_request):
  from ..services import params
  if not params.HAS_PARAMS or params.Params is None:
    return web.json_response({'ok': False, 'error': 'params_unavailable'}, status=503)
  try:
    value = await asyncio.to_thread(lambda: summary(params.Params()))
  except Exception:
    return web.json_response({'ok': False, 'error': 'vehicle_unavailable'}, status=503)
  return web.json_response({'ok': True, **value}, headers={'Cache-Control': 'no-store'})


async def api_change(request):
  return await apply_change(request, write)


def register(app: web.Application) -> None:
  app.router.add_get('/api/vehicle/settings', api_list)
  app.router.add_post('/api/vehicle/settings', api_change)
