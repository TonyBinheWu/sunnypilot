import asyncio
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

@pytest.fixture
def stream(monkeypatch):
  # Load only this HTTP feature; unrelated Bluetooth/device routes require Linux.
  name = "openpilot.selfdrive.carrot.server.features.stream"
  diagnostics = ModuleType("openpilot.selfdrive.carrot.server.services.vision_diag")
  diagnostics.record_stream_proxy_event = lambda event: None
  monkeypatch.setitem(sys.modules, diagnostics.__name__, diagnostics)
  spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "features/stream.py")
  module = importlib.util.module_from_spec(spec)
  spec.loader.exec_module(module)
  return module


@pytest.mark.parametrize("cluster_hud", [0, 1])
@pytest.mark.parametrize("status", [200, 409])
def test_stream_with_hud_preserves_upstream_response(monkeypatch, stream, cluster_hud, status):
  body = b'{"cameras":["road"],"client_id":"browser"}'
  answer = json.dumps({"sdp": "answer"} if status == 200 else {"code": "carrot_vision_busy"}).encode()
  response = SimpleNamespace(status=status, headers={"Content-Type": "application/json"}, read=AsyncMock(return_value=answer))
  session = MagicMock()
  session.post.return_value.__aenter__ = AsyncMock(return_value=response)
  session.post.return_value.__aexit__ = AsyncMock(return_value=False)
  params = MagicMock()
  params.get_int.return_value = cluster_hud
  request = SimpleNamespace(
    app={"params": params, "http": session}, remote="127.0.0.1",
    headers={"Content-Type": "application/json"}, read=AsyncMock(return_value=body),
  )
  events = []
  monkeypatch.setattr(stream, "record_stream_proxy_event", events.append)

  result = asyncio.run(stream.proxy_stream(request))

  assert result.status == status
  assert result.body == answer
  assert result.headers["Content-Type"] == "application/json"
  assert session.post.call_args.args == (stream.WEBRTCD_URL,)
  assert session.post.call_args.kwargs["data"] == body
  assert events[-1]["ok"] == (status == 200)


def test_camera_preview_uses_selected_lens_and_rejects_stale_frames(monkeypatch, stream):
  selected = []
  class Camera:
    def __init__(self, name, lens, conflate):
      selected.append(lens)
      self.timestamp_eof = (10 if lens == "road" else 9) * 10**9

    def is_connected(self):
      return True

    def recv(self, timeout):
      return SimpleNamespace(width=640, height=360)

  def stub(name, **attrs):
    monkeypatch.setitem(sys.modules, name, SimpleNamespace(**attrs))

  stub("msgq.visionipc", VisionIpcClient=Camera, VisionStreamType=SimpleNamespace(VISION_STREAM_WIDE_ROAD="wide", VISION_STREAM_ROAD="road"))
  stub("openpilot.selfdrive.ui.onroad.scene_objects", preview_size=lambda w,h,limit=640:(w,h), resized_bgr=lambda *args:None)
  stub("openpilot.sunnypilot.formosalink.cameras", camera_clock=lambda:10)
  stub("cv2", IMWRITE_JPEG_QUALITY=1, imencode=lambda *args:(True, memoryview(b"jpeg")))
  async def run():
    app = {"params": MagicMock()}
    ctx = stream.cockpit_camera_context(app)
    await anext(ctx)
    try:
      req = SimpleNamespace(app=app, headers={"X-Cockpit-Preview":"1"}, match_info={"lens":"road"})
      app["params"].get_bool.return_value = False
      with pytest.raises(stream.web.HTTPForbidden):
        await stream.cockpit_camera(req)
      app["params"].get_bool.return_value = True
      assert (await stream.cockpit_camera(req)).body == b"jpeg"
      with pytest.raises(stream.web.HTTPTooManyRequests):
        await stream.cockpit_camera(req)
      await asyncio.sleep(.25)
      req.match_info["lens"] = "wide"
      with pytest.raises(stream.web.HTTPServiceUnavailable):
        await stream.cockpit_camera(req)
      assert selected == ["road", "wide"]
    finally:
      await ctx.aclose()
  asyncio.run(run())
