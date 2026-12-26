import asyncio
import struct
import time
from types import SimpleNamespace as NS

import pytest
from aiohttp import WSMsgType, web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import road_video as rv


def frame(i, key=False, kind="fullHEVC", data=b"data"):
  idx = NS(type=kind, flags=rv.KEYFRAME if key else 0, frameId=i, timestampEof=i * 50)
  return NS(idx=idx, header=b"sets" if key else b"", data=data, width=1344, height=760)


def number(message):
  return rv.HEAD.unpack_from(message)[5]


def test_message_layout():
  key, message = rv.pack(frame(7, True))
  assert key and rv.HEAD.unpack_from(message) == (rv.MAGIC, 1, 1344, 760, 4, 7, 350) and message[rv.HEAD.size:] == b"setsdata"
  assert rv.HEAD.size == 24 and struct.calcsize("<4sBxHHHIQ") == 24
  assert rv.pack(frame(8))[1][rv.HEAD.size:] == b"data"
  for bad in (frame(1, kind="qcameraH264"), frame(1, data=b""), NS(**{**vars(frame(1, True)), "header": b""})):
    assert rv.pack(bad) is None


def test_the_capnp_message_is_understood():
  from openpilot.cereal import messaging
  message = messaging.new_message("roadEncodeData")
  e = message.roadEncodeData
  e.idx.type, e.idx.flags, e.idx.frameId, e.header, e.data, e.width, e.height = "fullHEVC", rv.KEYFRAME, 9, b"h", b"d", 1928, 1208
  assert rv.pack(messaging.log_from_bytes(message.to_bytes()).roadEncodeData)[0] is True


def test_a_slow_viewer_continues_at_a_keyframe():
  async def run():
    viewer = rv.Viewer("a")
    viewer.offer(False, b"0")
    assert not viewer.frames
    viewer.offer(True, b"K")
    for i in range(rv.QUEUE - 1):
      viewer.offer(False, b"%d" % i)
    viewer.offer(False, b"late")
    assert not viewer.frames and not viewer.started
    viewer.offer(False, b"x")
    viewer.offer(True, b"K2")
    assert list(viewer.frames) == [b"K2"]
  asyncio.run(run())


@pytest.fixture
def device(monkeypatch):
  values = {"CarrotVisionEnabled": 1, "CarrotVisionViewers": 1}
  state = NS(values=values, frames=True)

  def source(stop):
    i = 100
    while not stop.is_set():
      time.sleep(.01)
      if state.frames:
        yield frame(i, i % 5 == 0)
        i += 1

  async def start(app_ready):
    app = web.Application()
    app["params"] = NS(get_bool=lambda k: bool(values[k]), get_int=lambda k: values[k])
    rv.register(app)
    app["road_video"].source = source
    async with TestClient(TestServer(app)) as client:
      await app_ready(client, app)
  state.start = lambda check: asyncio.run(start(check))
  return state


async def first(ws):
  assert (await ws.receive(5)).type == WSMsgType.TEXT
  message = await ws.receive(5)
  assert message.type == WSMsgType.BINARY and rv.HEAD.unpack_from(message.data)[1] == 1
  return number(message.data)


def test_frames_arrive_in_order_and_reading_ends_with_the_last_viewer(device):
  async def check(client, app):
    ws = await client.ws_connect("/ws/road_video?device=a")
    at = await first(ws)
    for i in range(1, 12):
      assert number((await ws.receive(5)).data) == at + i
    reader = app["road_video"].thread
    await ws.close()
    for _ in range(50):
      await asyncio.sleep(.02)
      if not reader.is_alive():
        break
    assert not reader.is_alive() and not app["road_video"].viewers and app["road_video"].thread is None
  device.start(check)


def test_one_viewer_unless_more_are_allowed(device):
  async def check(client, _app):
    a = await client.ws_connect("/ws/road_video?device=a")
    await first(a)
    b = await client.ws_connect("/ws/road_video?device=b")
    assert (await b.receive(5)).data == 4409
    device.values["CarrotVisionViewers"] = 2
    b = await client.ws_connect("/ws/road_video?device=b")
    await first(b)
    again = await client.ws_connect("/ws/road_video?device=a")   # the same screen replaces itself
    await first(again)
    while (message := await a.receive(5)).type == WSMsgType.BINARY:
      pass
    assert message.data == 4410
    c = await client.ws_connect("/ws/road_video?device=c&takeover=1")
    await first(c)
    while (message := await b.receive(5)).type == WSMsgType.BINARY:
      pass
    assert message.data == 4410
  device.start(check)


def test_without_video_the_browser_is_told(device, monkeypatch):
  monkeypatch.setattr(rv, "FIRST_FRAME", .2)
  device.frames = False

  async def check(client, _app):
    ws = await client.ws_connect("/ws/road_video")
    assert (await ws.receive(5)).data == 4404
  device.start(check)


def test_only_our_own_pages_and_only_when_allowed(device):
  async def check(client, _app):
    assert (await client.get("/ws/road_video", headers={"Origin": "http://evil.example"})).status == 403
    device.values["CarrotVisionEnabled"] = 0
    assert (await client.get("/ws/road_video")).status == 403
  device.start(check)
