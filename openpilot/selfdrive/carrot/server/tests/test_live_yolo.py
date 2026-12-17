import asyncio
import json
import time

import numpy as np
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features.live_yolo import live_yolo, road_sample
from openpilot.selfdrive.ui.onroad import scene_yolo_preview as preview
from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock


def packet():
  return {'lens': 'road', 'stamp': 10., 'eof': 9_900_000_000, 'frame': 17,
          'imageSize': [640, 400], 'imageBoxes': [['car', 0, 2500, 4000, 7500]]}


def test_source_pixels_are_clipped_with_no_second_inference():
  worker = preview.Preview({0, 1})
  seen = []
  image = np.zeros((400, 640, 3), dtype=np.uint8)

  def detect(frame):
    seen.append(frame)
    return [('car', (-.1, .25, .5, .5)), ('unknown', (0., 0., .5, .5)), ('person', (.2, .5, 0., .5))]

  worker.detect = detect
  row = worker.infer(image, 'road', 17, 10., 9_900_000_000, ())
  assert len(seen) == 1 and seen[0] is image
  assert row['imageBoxes'] == packet()['imageBoxes']
  assert road_sample(row, 10., 10.) == {'lens': 'road', 'frame': 17, 'eof': 9_900_000_000,
                                        'size': [640, 400], 'boxes': row['imageBoxes'], 'ttl': pytest.approx(550, abs=1)}
  assert worker.infer(image, 'wide', 18, 10., 9_900_000_000, ())['imageBoxes'] == []
  assert len(preview.live_boxes(detect(image)*30)) == 24


@pytest.mark.parametrize('delta', [
  {'lens': 'wide'}, {'stamp': 11.}, {'stamp': 9.}, {'eof': 11_000_000_000}, {'eof': 8_000_000_000},
  {'frame': True}, {'imageSize': [640, 0]}, {'imageBoxes': None}, {'imageBoxes': [['car', 0, 10, 500, 9]]},
  {'imageBoxes': [['person', 1, 2, 5, 10001]]}, {'imageBoxes': [['unknown', 1, 2, 3, 4]]},
])
def test_reject_unusable_samples(delta):
  assert road_sample(packet() | delta, 10., 10.) is None


def test_stream_ignores_partial_and_wide_packets(monkeypatch, tmp_path):
  file = tmp_path / 'packet.json'
  monkeypatch.setattr(preview, 'PACKET', file)
  file.write_text('{')

  async def listen():
    app = web.Application()
    app.router.add_get('/api/cockpit/live-yolo', live_yolo)
    async with TestClient(TestServer(app)) as client:
      async with client.get('/api/cockpit/live-yolo') as response:
        assert response.content_type == 'text/event-stream'
        assert await response.content.readuntil(b'\n\n') == b': live\n\n'
        for lens in ('wide', 'road'):
          file.write_text(json.dumps(packet() | {'lens': lens, 'stamp': time.monotonic(), 'eof': int(camera_clock()*1e9)}))
          await asyncio.sleep(.08)
        event = await asyncio.wait_for(response.content.readuntil(b'\n\n'), 1)
        sample = json.loads(event.removeprefix(b'data: '))
        assert sample['lens'] == 'road' and sample['boxes'] == packet()['imageBoxes']
        assert 0 < sample['ttl'] <= 650
  asyncio.run(listen())
