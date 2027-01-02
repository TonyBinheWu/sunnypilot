"""Joining FormosaLink from the cockpit: whether this device belongs to an account, and the link that binds it. The same enrollment as on the screen of
the device (sunnypilot/formosalink/ui.py), and like there only with the ignition off. Whoever opens the link still signs in and confirms it on the
website. What may be done from afar stays a choice on the device itself."""
import asyncio
import time

from aiohttp import web

from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page

NO_STORE = {'Cache-Control': 'no-store'}
PAUSE = 3.  # s between two enrollments


def _flag(params, name):
  try:
    return params.get_bool(name) is True
  except Exception:
    return False


def state(app, ask=False):
  """state: none, pending, paired, revoked or unknown. ask: asks the server, otherwise only what the device knows."""
  from openpilot.sunnypilot.formosalink.connection_status import is_online
  from openpilot.sunnypilot.formosalink.identity import read
  from openpilot.sunnypilot.formosalink.pairing import DEFAULT_ORIGIN, pairing_status
  params, folder = app.get('params'), _folder(app)
  row = {'ok': True, 'state': 'none', 'online': False, 'offroad': _flag(params, 'IsOffroad'), 'remoteWeb': _flag(params, 'FormosaLinkRemoteWeb'), 'site': DEFAULT_ORIGIN}
  try:
    origin = read(folder)[0]['origin']
  except (OSError, ValueError, KeyError, TypeError):
    return row
  row.update(site=origin, online=_flag(params, 'FormosaLinkEnabled') and is_online(origin), state='unknown')
  if row['online']:
    row['state'] = 'paired'
  elif ask:
    try:
      row['state'] = pairing_status(folder)['state']
    except Exception:  # no network, or the server does not know us
      pass
  return row


def _folder(app):
  from openpilot.sunnypilot.formosalink.identity import default_directory
  return app.get('formosalink_directory') or default_directory()


async def show(request):
  return web.json_response(await asyncio.to_thread(state, request.app, request.query.get('ask') == '1'), headers=NO_STORE)


async def pair(request):
  require_own_page(request)
  params = request.app.get('params')
  if not _flag(params, 'IsOffroad'):
    return web.json_response({'ok': False, 'error': 'offroad_required'}, status=409, headers=NO_STORE)
  clock = request.app['formosalink_pairing']
  if time.monotonic() - clock['at'] < PAUSE:
    return web.json_response({'ok': False, 'error': 'busy'}, status=409, headers=NO_STORE)
  clock['at'] = time.monotonic()
  from openpilot.sunnypilot.formosalink.pairing import request_pairing
  try:
    result = await asyncio.to_thread(request_pairing, _folder(request.app))
  except Exception:  # never log identity material or the link
    return web.json_response({'ok': False, 'error': 'unreachable'}, status=502, headers=NO_STORE)
  params.put_bool('FormosaLinkEnabled', True)
  return web.json_response({'ok': True, 'state': result['state'], 'url': result.get('url'), 'expires': result.get('expires_at')}, headers=NO_STORE)


def register(app):
  app['formosalink_pairing'] = {'at': -PAUSE}
  app.router.add_get('/api/formosalink', show)
  app.router.add_post('/api/formosalink/pair', pair)
