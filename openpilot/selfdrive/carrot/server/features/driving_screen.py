import asyncio
import time
from urllib.parse import urlsplit

from aiohttp import web

from openpilot.common.driving_screen import MAX_AGE_NS, request_frame
from ..driving_models import device_params


async def driving_frame(request):
  # Same-origin application requests only. A cross-origin image or form cannot start capture.
  origin = request.headers.get('Origin')
  if (request.headers.get('X-Carrot-View') != 'driving' or request.headers.get('Sec-Fetch-Site') == 'cross-site' or
      (origin and (urlsplit(origin).scheme, urlsplit(origin).netloc) != (request.scheme, request.host))):
    raise web.HTTPForbidden()
  headers = {'Cache-Control': 'no-store', 'Cross-Origin-Resource-Policy': 'same-origin'}
  params = device_params()
  if params is None or not params.get_bool('CarrotVisionEnabled'):
    return web.Response(status=403, headers=headers)
  if not params.get_bool('IsOnroad') or params.get_bool('IsOffroad'):
    return web.Response(status=204, headers=headers)
  frame = await asyncio.to_thread(request_frame, last_frame_id=request.headers.get('X-Last-Frame'))
  if frame:
    stamp, jpeg = frame
    ttl = (MAX_AGE_NS - (time.monotonic_ns() - stamp)) // 1_000_000
    if ttl > 0:
      headers['X-Frame-Remaining-Ms'] = str(ttl)
      headers['X-Frame-Id'] = str(stamp)
      if jpeg is None:
        return web.Response(status=304, headers=headers)
      return web.Response(body=jpeg, content_type='image/jpeg', headers=headers)
  return web.Response(status=204, headers=headers)
