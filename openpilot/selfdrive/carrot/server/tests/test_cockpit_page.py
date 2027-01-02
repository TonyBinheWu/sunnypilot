import asyncio
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import static
from openpilot.selfdrive.carrot.server.services.static_assets import create_static_cache_middleware


@pytest.mark.parametrize('name,query', [('cab.html', {}), ('cockpit.html', {'classic': '1'})])
def test_cockpit_page_is_uncached_and_fingerprints_assets(tmp_path, monkeypatch, name, query):
  (tmp_path / 'css').mkdir()
  (tmp_path / 'js').mkdir()
  (tmp_path / 'css/cockpit.css').write_text('body{color:black}', encoding='utf-8')
  (tmp_path / 'js/cockpit.js').write_text('window.test=1;', encoding='utf-8')
  (tmp_path / name).write_text(
    '<link rel="stylesheet" href="/css/cockpit.css"><script src="/js/cockpit.js"></script>', encoding='utf-8')
  monkeypatch.setattr(static, 'WEB_DIR', str(tmp_path))
  response = asyncio.run(static.handle_cockpit(SimpleNamespace(query=query)))
  assert response.status == 200
  assert response.headers['Cache-Control'] == 'no-store'
  assert '/css/cockpit.css?v=' in response.text
  assert '/js/cockpit.js?v=' in response.text


def test_the_wrap_center_has_a_page_of_its_own(tmp_path, monkeypatch):
  (tmp_path / 'wrap.html').write_text('<title>x</title>', encoding='utf-8')
  monkeypatch.setattr(static, 'WEB_DIR', str(tmp_path))
  response = asyncio.run(static.handle_wrap(SimpleNamespace(query={})))
  assert response.status == 200 and response.text == '<title>x</title>'


def test_missing_cockpit_page_has_explicit_update_failure(tmp_path, monkeypatch):
  monkeypatch.setattr(static, 'WEB_DIR', str(tmp_path))
  with pytest.raises(web.HTTPServiceUnavailable) as error:
    asyncio.run(static.handle_cockpit(SimpleNamespace(query={})))
  assert '更新' in error.value.text


def test_cockpit_sorento_fallback_serves_device_mesh(tmp_path, monkeypatch):
  showroom = tmp_path / 'assets/showroom'
  showroom.mkdir(parents=True)
  (showroom / 'sorento.bin').write_bytes(b'updated chassis')
  monkeypatch.setattr(static, 'WEB_DIR', str(tmp_path))

  async def request_mesh():
    app = web.Application()
    static.register(app)
    async with TestClient(TestServer(app)) as client:
      mesh = await client.get('/cockpit/models/sorento.bin')
      assert mesh.status == 200 and await mesh.read() == b'updated chassis'
      assert mesh.headers['Cache-Control'] == 'no-cache'

  asyncio.run(request_mesh())


def test_vehicle_preview_entry_serves_html_modules_and_revalidates_mesh(tmp_path, monkeypatch):
  preview_dir = tmp_path / 'previews/model-y'
  preview_dir.mkdir(parents=True)
  (preview_dir / 'index.html').write_text('<title>CarrotPilot</title>', encoding='utf-8')
  (preview_dir / 'cockpit.js').write_text('export const x=1', encoding='utf-8')
  (preview_dir / 'parked-car.bin').write_bytes(b'geometry')
  monkeypatch.setattr(static, 'WEB_DIR', str(tmp_path))

  async def request_preview():
    app = web.Application(middlewares=[create_static_cache_middleware(str(tmp_path))])
    static.register(app)
    app.router.add_static('/', str(tmp_path), show_index=True)
    async with TestClient(TestServer(app)) as client:
      entry = await client.get('/previews/model-y/?from=cockpit')
      assert entry.status == 200 and await entry.text() == '<title>CarrotPilot</title>'
      module = await client.get('/previews/model-y/cockpit.js')
      assert module.content_type == 'text/javascript'
      mesh = await client.get('/previews/model-y/parked-car.bin')
      assert await mesh.read() == b'geometry'
      for response in (entry, module, mesh):
        assert response.headers['Cache-Control'] == 'no-cache'
      cached = await client.get('/previews/model-y/parked-car.bin', headers={'If-None-Match': mesh.headers['ETag']})
      assert cached.status == 304

  asyncio.run(request_preview())
