import asyncio
import io
import importlib.util
from pathlib import Path
import time

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from openpilot.common import driving_screen as frames
from openpilot.selfdrive.ui.driving_screen import DrivingScreen


def test_capture_requires_a_viewer_and_current_road_layout(tmp_path):
  capture = DrivingScreen(tmp_path)
  reads = []
  def pixels(limit):
    reads.append(limit)
    return 32, 16, bytes([45, 128, 221, 255]) * 512
  try:
    capture.update(lambda: True, pixels)
    assert not reads
    assert frames.request_frame(tmp_path) is None
    capture.next_check = 0
    capture.update(lambda: False, pixels)
    assert not reads
    capture.next_check = 0
    capture.update(lambda: True, pixels)
    capture.job.result(timeout=5)
    capture.update(lambda: True, pixels)
    stamp, data = frames.request_frame(tmp_path)
    with Image.open(io.BytesIO(data)) as image:
      assert image.format == 'JPEG' and image.size == (32, 16)
    assert len(reads) == 1
    capture.update(lambda: False, pixels)
    assert frames.request_frame(tmp_path) is None
    capture.next_check = 0
    capture.update(lambda: True, pixels)
    capture.job.result(timeout=5)
    capture.update(lambda: False, pixels)
    assert frames.request_frame(tmp_path) is None  # late encode after a menu opened
    frames.publish(tmp_path, stamp - frames.MAX_AGE_NS, data)
    assert frames.request_frame(tmp_path) is None
  finally:
    capture.close()


def test_original_web_connection_reads_only_live_driving_frames(monkeypatch, tmp_path):
  spec = importlib.util.spec_from_file_location('openpilot.selfdrive.carrot.server.features.driving_screen',
                                                Path(__file__).parents[2]/'carrot/server/features/driving_screen.py')
  api = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(api)
  flags = {'CarrotVisionEnabled': True, 'IsOnroad': True}
  params = type('Params', (), {'get_bool': lambda self, key: flags.get(key, False)})()
  monkeypatch.setattr(api, 'device_params', lambda: params)
  monkeypatch.setattr(api, 'request_frame', lambda: frames.request_frame(tmp_path))
  async def run():
    app = web.Application()
    app.router.add_get('/frame', api.driving_frame, allow_head=False)
    async with TestClient(TestServer(app)) as client:
      headers = {'X-Carrot-View':'driving'}
      assert (await client.get('/frame')).status == 403
      assert (await client.get('/frame', headers={**headers, 'Origin':'https://other.example'})).status == 403
      assert (await client.post('/frame', headers=headers)).status == 405
      flags['CarrotVisionEnabled'] = False
      assert (await client.get('/frame', headers=headers)).status == 403
      flags['CarrotVisionEnabled'] = flags['IsOffroad'] = True
      assert (await client.get('/frame', headers=headers)).status == 204
      assert not (tmp_path/'viewer').exists()
      flags['IsOffroad'] = False
      assert (await client.get('/frame', headers=headers)).status == 204
      stamp = time.monotonic_ns()
      frames.publish(tmp_path, stamp, b'jpeg')
      response = await client.get('/frame', headers=headers)
      assert await response.read() == b'jpeg' and response.headers['Cache-Control'] == 'no-store'
      assert response.headers['X-Frame-Id'] == str(stamp)
      assert (await client.get('/frame', headers={**headers, 'X-Last-Frame':str(stamp)})).status == 304
  asyncio.run(run())
