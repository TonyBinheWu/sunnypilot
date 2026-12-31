"""When the driver took over and why, see navigation/takeovers.py. The answers stay on the device and in the log of the drive."""
import asyncio
import os

from aiohttp import web

from openpilot.selfdrive.navigation import takeovers
from .dashcam import catalog
from .dashcam.paths import safe_segment

SHOWN = 60


def listed():
  """Newest first, with whether the recording of that minute is still there and complete."""
  given, result = takeovers.answers(), []
  for row in reversed(takeovers.rows()[-SHOWN:]):
    segment = str(row.get('segment') or '')
    folder = os.path.join(catalog.DASHCAM_ROOT, segment)
    try:
      kept = bool(safe_segment(segment)) and not any(n.endswith('.lock') for n in os.listdir(folder))
    except (OSError, web.HTTPBadRequest):
      kept = False
    result.append({**{key: row.get(key) for key in ('id', 'time', 'what', 'speed', 'angle', 'seconds', 'at')}, 'segment': segment if kept else '',
                   'reason': given.get(row['id'])})
  return result


async def api_list(_request: web.Request) -> web.Response:
  return web.json_response({'ok': True, 'rows': await asyncio.to_thread(listed)}, headers={'Cache-Control': 'no-store'})


async def api_answer(request: web.Request) -> web.Response:
  try:
    body = await request.json()
    number, reason = body['id'], body['reason']
    if not isinstance(number, str) or not isinstance(reason, str | None):
      raise ValueError('type')
    await asyncio.to_thread(takeovers.answer, number, reason)
  except (ValueError, KeyError, TypeError):
    return web.json_response({'ok': False, 'error': 'unknown'}, status=400)
  except OSError:
    return web.json_response({'ok': False, 'error': 'storage'}, status=507)
  from openpilot.common.swaglog import cloudlog
  cloudlog.event('takeover_reason', id=number, reason=reason)
  return web.json_response({'ok': True})


def register(app: web.Application) -> None:
  app.router.add_get('/api/takeovers', api_list)
  app.router.add_post('/api/takeovers', api_answer)
