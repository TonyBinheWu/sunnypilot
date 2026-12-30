"""Vehicle and harness summary for the simplified web home, with a parked-only harness change."""
import asyncio
import json
from urllib.parse import urlsplit

from aiohttp import web

from .intro.reconfigure import LOCK, SetupError
from .intro.routes import _reconfigure_guard, _setup_error

CHOICES = {'CanfdHDA2': (0, 1, 2), 'HyundaiCameraSCC': (0, 1, 2, 3)}


def describe(raw):
  """The last recognized vehicle. A missing or damaged value is reported as unknown."""
  unknown = {'brand': '', 'canfd': None, 'hda2': None, 'longitudinal': None, 'harness': 'unknown'}
  if not raw:
    return unknown
  try:
    from openpilot.cereal import car
    from opendbc.car.hyundai.values import HyundaiFlags
    with car.CarParams.from_bytes(raw) as cp:
      if cp.brand in ('', 'mock'):
        return unknown
      canfd = cp.brand == 'hyundai' and bool(cp.flags & HyundaiFlags.CANFD)
      return {
        'brand': str(cp.brand),
        'canfd': canfd,
        'hda2': bool(cp.flags & HyundaiFlags.CANFD_HDA2) if canfd else None,
        'longitudinal': 'openpilot' if cp.openpilotLongitudinalControl else 'stock',
        # car_helpers.py keeps CAN-FD cars passive only when the harness cannot work.
        'harness': ('mismatch' if cp.dashcamOnly else 'ok') if canfd else 'not_applicable',
      }
  except Exception:
    return unknown


def summary(params):
  return {**describe(params.get('CarParamsPersistent')),
          'offroad': params.get_bool('IsOffroad') and not params.get_bool('IsOnroad'),
          'settings': {key: params.get_int(key) for key in CHOICES}}


def change(params, body, guard, record, choices=CHOICES, bools=frozenset()):
  """Write all settings of one request together. A partial change is undone."""
  def read(key):
    return int(params.get_bool(key)) if key in bools else params.get_int(key)

  def write(key, value):
    params.put_bool(key, bool(value)) if key in bools else params.put_int(key, value)

  if not isinstance(body, dict) or not body or not set(body) <= set(choices) or \
     any(type(value) is not int or value not in choices[key] for key, value in body.items()):
    raise SetupError('invalid_selection')
  with LOCK:
    guard()
    before = {key: read(key) for key in body}
    written = []
    try:
      for key, value in body.items():
        if before[key] == value:
          continue
        guard()
        written.append(key)
        write(key, value)
        if read(key) != value:
          raise SetupError('write_failed')
    except Exception as exc:
      failed = []
      for key in reversed(written):
        try:
          write(key, before[key])
          if read(key) != before[key]:
            failed.append(key)
        except Exception:
          failed.append(key)
      raise SetupError('rollback_incomplete' if failed else getattr(exc, 'code', 'write_failed'), rollback_failed=failed) from exc
    for key in written:
      record(key, before[key], body[key])
  return bool(written)


async def api_summary(_request):
  from ..services import params
  if not params.HAS_PARAMS or params.Params is None:
    return web.json_response({'ok': False, 'error': 'params_unavailable'}, status=503)
  try:
    from openpilot.common.restart_guard import restart_block
    value = await asyncio.to_thread(lambda: {**summary(params.Params()), 'can_restart': not restart_block()})
  except Exception:
    return web.json_response({'ok': False, 'error': 'vehicle_unavailable'}, status=503)
  return web.json_response({'ok': True, **value}, headers={'Cache-Control': 'no-store'})


async def api_harness(request):
  return await apply_change(request, change)


async def apply_change(request, write):
  """A same-origin JSON body, written only with the ignition off. write may ask its guard to accept a stopped car in P as well."""
  from ..services import params
  from ..services.param_changes import append_param_change
  origin = request.headers.get('Origin')
  if (origin and urlsplit(origin).netloc != request.host) or request.headers.get('Sec-Fetch-Site') == 'cross-site':
    return web.json_response({'ok': False, 'error': 'same_origin_required'}, status=403)
  if request.content_type != 'application/json' or (request.content_length or 0) > 1024:
    return web.json_response({'ok': False, 'error': 'invalid_selection'}, status=400)
  try:
    body = await request.json()
  except json.JSONDecodeError:
    return web.json_response({'ok': False, 'error': 'invalid_selection'}, status=400)
  try:
    if not params.HAS_PARAMS or params.Params is None:
      raise SetupError('params_unavailable')
    changed = await asyncio.to_thread(
      write, params.Params(), body, lambda offroad_only=True: _reconfigure_guard(request.app, offroad_only=offroad_only),
      lambda key, before, after: append_param_change(key, before, after, source='web_ui', engaged=False))
    return web.json_response({'ok': True, 'changed': changed})
  except SetupError as exc:
    return _setup_error(exc)
  except Exception:
    return web.json_response({'ok': False, 'error': 'vehicle_unavailable'}, status=503)


def register(app: web.Application) -> None:
  app.router.add_get('/api/vehicle/summary', api_summary)
  app.router.add_post('/api/vehicle/harness', api_harness)
