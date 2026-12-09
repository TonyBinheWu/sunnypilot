import asyncio

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.services.static_assets import create_static_cache_middleware


def test_ort_modules_and_wasm_have_browser_compatible_mime_even_with_bad_os_mapping(tmp_path):
  async def check():
    app = web.Application(middlewares=[create_static_cache_middleware(str(tmp_path))])

    async def wrong_type(_request):
      return web.Response(body=b"export default 1", content_type="text/plain")

    app.router.add_get('/vendor/road-detector/ort/{name}', wrong_type)
    app.router.add_get('/vendor/raylib/{name}', wrong_type)
    app.router.add_get('/js/shared/{name}', wrong_type)
    app.router.add_get('/unrelated.mjs', wrong_type)
    async with TestClient(TestServer(app)) as client:
      for path, expected in [('/vendor/road-detector/ort/runtime.mjs', 'text/javascript'),
                             ('/vendor/road-detector/ort/runtime.wasm', 'application/wasm'),
                             ('/vendor/raylib/tiles.wasm', 'application/wasm'),
                             ('/js/shared/raylib_surfaces.mjs', 'text/javascript'),
                             ('/js/shared/raylib_web.mjs', 'text/javascript')]:
        response = await client.get(path)
        assert response.content_type == expected
        if 'raylib' in path:
          assert response.headers['Cache-Control'] == 'no-cache'
      response = await client.get('/unrelated.mjs')
      assert response.content_type == 'text/plain'

  asyncio.run(check())
