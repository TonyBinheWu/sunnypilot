"""The road video as the device records it, passed on without encoding it again.

encoderd makes full size HEVC of every onroad frame anyway, also when nothing is recorded. A frame is one message here, so
the 20 messages a second cost far less than the encrypted packets of the WebRTC stream. The browser wraps the frames for its
hardware decoder. A viewer that cannot keep up misses frames until the next keyframe, it never slows down the others.
"""
import asyncio
from collections import deque
import json
import struct
import threading
from urllib.parse import urlsplit

from aiohttp import WSCloseCode, WSMsgType, web

SERVICE = "roadEncodeData"
HEAD = struct.Struct("<4sBxHHHIQ")  # magic, 1 = keyframe, width, height, length of the parameter sets, frame, end of exposure in ns
MAGIC = b"CVH1"
KEYFRAME = 0x8        # V4L2_BUF_FLAG_KEYFRAME
MAX_FRAME = 4 << 20
QUEUE = 12            # 0.6 s behind: skip to the next keyframe
FIRST_FRAME = 2.5     # s, longer than the time between two keyframes
MAX_VIEWERS = 3


def pack(encoded) -> tuple[bool, bytes] | None:
  """One EncodeData as a message, or None when it is not a usable HEVC frame."""
  if str(encoded.idx.type) != "fullHEVC":
    return None
  data, key = encoded.data, bool(encoded.idx.flags & KEYFRAME)
  sets = encoded.header if key else b""
  if not 0 < len(data) <= MAX_FRAME or len(sets) > 4096 or key and not sets:
    return None
  return key, HEAD.pack(MAGIC, key, encoded.width, encoded.height, len(sets), encoded.idx.frameId, encoded.idx.timestampEof) + sets + data


class Viewer:
  def __init__(self, name):
    self.name, self.frames, self.wake, self.started = name, deque(), asyncio.Event(), False
    self.dropped, self.closed = 0, False

  def offer(self, key, message):
    if self.started and len(self.frames) >= QUEUE:
      self.dropped += len(self.frames)
      self.frames.clear()
      self.started = False
    if key:
      self.started = True
    if not self.started:
      self.dropped += 1
      return
    self.frames.append(message)
    self.wake.set()

  def close(self):
    self.closed = True
    self.wake.set()


class Relay:
  """Reads the frames in one thread while somebody watches."""
  def __init__(self, source=None):
    self.viewers: list[Viewer] = []
    self.source, self.thread, self.stop, self.loop = source or self._frames, None, None, None

  @staticmethod
  def _frames(stop):
    from openpilot.cereal import messaging
    socket = messaging.sub_sock(SERVICE, timeout=300)
    while not stop.is_set():
      message = messaging.recv_one(socket)
      if message is not None:
        yield message.roadEncodeData

  def _read(self, stop):
    for encoded in self.source(stop):
      if stop.is_set():
        return
      try:
        packed = pack(encoded)
      except Exception:
        continue
      if packed is not None:
        self.loop.call_soon_threadsafe(self._share, stop, *packed)

  def _share(self, stop, key, message):
    if stop is self.stop:
      for viewer in self.viewers:
        viewer.offer(key, message)

  def add(self, viewer):
    self.viewers.append(viewer)
    if self.stop is None:
      self.loop, self.stop = asyncio.get_running_loop(), threading.Event()
      self.thread = threading.Thread(target=self._read, args=(self.stop,), name="road-video", daemon=True)
      self.thread.start()

  def remove(self, viewer):
    if viewer in self.viewers:
      self.viewers.remove(viewer)
    if not self.viewers and self.stop is not None:
      self.stop.set()
      self.stop = self.thread = None


def allowed_viewers(params) -> int:
  try:
    return max(1, min(MAX_VIEWERS, int(params.get_int("CarrotVisionViewers"))))
  except Exception:
    return 1


async def ws_road_video(request):
  # A page of another site could open this socket too, and the picture shows where the car is.
  origin = request.headers.get("Origin")
  if origin and urlsplit(origin).netloc != request.host:
    raise web.HTTPForbidden()
  params, relay = request.app.get("params"), request.app["road_video"]
  if params is None or not params.get_bool("CarrotVisionEnabled"):
    raise web.HTTPForbidden()
  name, takeover = request.query.get("device", "")[:128] or str(request.remote), request.query.get("takeover") == "1"
  ws = web.WebSocketResponse(heartbeat=10, max_msg_size=4096, compress=False)
  await ws.prepare(request)
  others = [v for v in relay.viewers if v.name != name]
  too_many = others[:max(0, len(others) + 1 - allowed_viewers(params))]
  if too_many and not takeover:
    await ws.close(code=4409, message=b"busy")
    return ws
  for old in [v for v in relay.viewers if v.name == name] + too_many:
    relay.remove(old)
    old.close()
  viewer = Viewer(name)
  relay.add(viewer)
  sender = asyncio.create_task(_send(ws, viewer))
  try:
    async for message in ws:
      if message.type == WSMsgType.ERROR:
        break
  finally:
    relay.remove(viewer)
    sender.cancel()
    await asyncio.gather(sender, return_exceptions=True)
  return ws


async def _send(ws, viewer):
  first = True
  try:
    while not viewer.closed:
      if not viewer.frames:
        viewer.wake.clear()
        # Parked or before the first keyframe there is nothing: the browser then takes the other stream
        await asyncio.wait_for(viewer.wake.wait(), FIRST_FRAME if first else 5.)
        continue
      message = viewer.frames.popleft()
      if first:
        await ws.send_str(json.dumps({"mode": "road-hevc-v1"}))
        first = False
      await ws.send_bytes(message)
    await ws.close(code=4410, message=b"replaced")
  except TimeoutError:
    await ws.close(code=4404, message=b"no video")
  except (ConnectionError, RuntimeError):
    pass
  finally:
    if not ws.closed:
      await ws.close(code=WSCloseCode.GOING_AWAY)


async def _shutdown(app):
  for viewer in list(app["road_video"].viewers):
    app["road_video"].remove(viewer)
    viewer.close()


def register(app: web.Application) -> None:
  app["road_video"] = Relay()
  app.on_shutdown.append(_shutdown)
  app.router.add_get("/ws/road_video", ws_road_video)
