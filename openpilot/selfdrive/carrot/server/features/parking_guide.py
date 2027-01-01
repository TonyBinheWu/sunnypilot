"""The driver asks for help with a parking space, or ends it. Nothing here reaches the car, see selfdrive/ui/parking_guide.py."""
from aiohttp import web


async def api_guide(request: web.Request) -> web.Response:
  state = request.app['planner_status_reader']
  try:
    body = await request.json()
    action, number = body['action'], body.get('space')
    if action not in ('start', 'stop', 'keep', 'back', 'again') or action == 'start' and type(number) is not int:
      raise ValueError('action')
  except (ValueError, KeyError, TypeError, AttributeError):
    return web.json_response({'ok': False, 'error': 'unknown'}, status=400)
  guide = state.get('parking_guide')
  if action == 'stop':
    if guide is not None:
      guide.stop()
    return web.json_response({'ok': True})
  if action != 'start':
    if guide is None or not {'keep': guide.keep, 'back': guide.back, 'again': guide.again}[action]():
      return web.json_response({'ok': False, 'error': 'not_now'}, status=409)
    return web.json_response({'ok': True})
  if guide is None or not guide.start(number, state.get('parking_rows', {})):
    return web.json_response({'ok': False, 'error': guide.reason or 'gone' if guide is not None else 'gone'}, status=409)
  return web.json_response({'ok': True})


def register(app: web.Application) -> None:
  app.router.add_post('/api/parking/guide', api_guide)
