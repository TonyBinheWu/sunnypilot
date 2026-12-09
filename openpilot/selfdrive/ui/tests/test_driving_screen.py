import asyncio
import io
import importlib.util
from pathlib import Path
import time

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from openpilot.common import driving_screen as frames
from openpilot.selfdrive.ui.driving_screen import DrivingScreen, encode_jpeg


def test_shared_rgba_produces_identical_jpeg():
  width, height = 83, 37
  raw = bytes((i * 13) % 256 for i in range(width * height * 4))
  with Image.frombytes('RGBA', (width, height), raw).convert('RGB') as old, io.BytesIO() as out:
    old.save(out, 'JPEG', quality=82)
    assert encode_jpeg(width, height, raw) == out.getvalue()
  assert encode_jpeg(width, height, bytes(len(raw))) == b''


def test_frame_poll_avoids_reading_duplicate_and_stale_jpeg(monkeypatch, tmp_path):
  clock = time.monotonic_ns()
  jpeg = b'j' * frames.MAX_BYTES
  assert frames.publish(tmp_path, clock, jpeg)
  reads = []
  original = Path.open

  class CountReads:
    def __init__(self, stream):
      self.stream = stream

    def __enter__(self):
      return self

    def __exit__(self, *exc):
      self.stream.close()

    def fileno(self):
      return self.stream.fileno()

    def read(self, size):
      reads.append(size)
      return self.stream.read(size)

  def track_open(path, *args, **kwargs):
    stream = original(path, *args, **kwargs)
    return CountReads(stream) if path == tmp_path/'frame' else stream

  monkeypatch.setattr(Path, 'open', track_open)
  assert frames.request_frame(tmp_path, last_frame_id=str(clock)) == (clock, None)
  assert reads == [8]
  reads.clear()
  assert frames.request_frame(tmp_path) == (clock, jpeg)
  assert reads == [8, len(jpeg)]
  reads.clear()
  monkeypatch.setattr(frames.time, 'monotonic_ns', lambda: clock + frames.MAX_AGE_NS)
  assert frames.request_frame(tmp_path, last_frame_id=str(clock)) is None
  assert reads == [8]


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
    (tmp_path/'viewer').unlink()
    capture.next_check = 0
    capture.update(lambda: True, pixels)
    assert capture.pool is None
    assert frames.request_frame(tmp_path) is None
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
  monkeypatch.setattr(api, 'request_frame', lambda **kw: frames.request_frame(tmp_path, **kw))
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
