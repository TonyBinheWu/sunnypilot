from concurrent.futures import ThreadPoolExecutor

import asyncio
import json
import time

from aiohttp import ClientSession, ClientTimeout, web

from ..config import WEBRTCD_URL
from ..services.vision_diag import record_stream_proxy_event


def _request_summary(body: bytes) -> dict:
  try:
    payload = json.loads(body.decode("utf-8", errors="replace"))
    return {
      "cameras": payload.get("cameras"),
      "bridge_services_in": payload.get("bridge_services_in"),
      "bridge_services_out": payload.get("bridge_services_out"),
      "client_id": str(payload.get("client_id") or "")[:128],
      "takeover": bool(payload.get("takeover")),
      "carrot_state": bool(payload.get("carrot_state")),
      "sdp_bytes": len(str(payload.get("sdp") or "")),
    }
  except Exception:
    return {}


async def proxy_stream(request: web.Request) -> web.StreamResponse:
  body = await request.read()
  ct = request.headers.get("Content-Type", "application/json")
  started_at = time.monotonic()
  base_event = {
    "client": request.remote or "",
    "content_type": ct,
    "request_bytes": len(body),
    **_request_summary(body),
  }

  sess: ClientSession = request.app["http"]

  try:
    async with sess.post(WEBRTCD_URL, data=body, headers={"Content-Type": ct},
                         timeout=ClientTimeout(total=5)) as resp:
      resp_body = await resp.read()
      out = web.Response(body=resp_body, status=resp.status)
      rct = resp.headers.get("Content-Type")
      if rct:
        out.headers["Content-Type"] = rct
      record_stream_proxy_event({
        **base_event,
        "ok": 200 <= resp.status < 300,
        "status": resp.status,
        "response_bytes": len(resp_body),
        "elapsed_ms": round((time.monotonic() - started_at) * 1000, 1),
      })
      return out
  except asyncio.CancelledError:
    raise
  except TimeoutError:
    record_stream_proxy_event({
      **base_event,
      "ok": False,
      "status": 504,
      "error": "webrtcd timeout",
      "elapsed_ms": round((time.monotonic() - started_at) * 1000, 1),
    })
    return web.json_response({"ok": False, "error": "webrtcd timeout"}, status=504)
  except Exception as e:
    record_stream_proxy_event({
      **base_event,
      "ok": False,
      "status": 502,
      "error": str(e),
      "elapsed_ms": round((time.monotonic() - started_at) * 1000, 1),
    })
    return web.json_response({"ok": False, "error": str(e)}, status=502)


async def cockpit_camera_context(app):
  # Keep the VisionIPC client on one worker thread. At most one capture is in flight.
  pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="cockpit-camera")
  client = lens = None
  task = idle = None
  next_capture = 0.

  def release():
    nonlocal client, lens
    client = lens = None

  def capture(selected):
    nonlocal client, lens
    import cv2
    from msgq.visionipc import VisionIpcClient, VisionStreamType
    from openpilot.selfdrive.ui.onroad.scene_objects import preview_size, resized_bgr
    from openpilot.sunnypilot.formosalink.cameras import camera_clock
    if client is None or lens != selected:
      stream = VisionStreamType.VISION_STREAM_WIDE_ROAD if selected == "wide" else VisionStreamType.VISION_STREAM_ROAD
      client, lens = VisionIpcClient("camerad", stream, True), selected
    if not client.is_connected() and not client.connect(False):
      return None
    buf = client.recv(100)
    if buf is None or not 0 <= camera_clock() - client.timestamp_eof * 1e-9 < .35:
      release()
      return None
    image = resized_bgr(buf, *preview_size(buf.width, buf.height, 960))
    ok, jpg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 82])
    return jpg.tobytes() if ok else None

  async def preview(request):
    nonlocal next_capture, task, idle
    params = app.get("params")
    if request.headers.get("X-Cockpit-Preview") != "1" or params is None or not params.get_bool("CarrotVisionEnabled"):
      raise web.HTTPForbidden()
    loop = asyncio.get_running_loop()
    if loop.time() < next_capture or task is not None and not task.done():
      raise web.HTTPTooManyRequests()
    next_capture = loop.time() + .24
    if idle is not None:
      idle.cancel()
    task = loop.run_in_executor(pool, capture, request.match_info["lens"])
    idle = loop.call_later(3, pool.submit, release)
    data = await asyncio.shield(task)
    if not data:
      raise web.HTTPServiceUnavailable()
    return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

  app["cockpit_camera_preview"] = preview
  try:
    yield
  finally:
    if idle is not None:
      idle.cancel()
    pool.submit(release)
    pool.shutdown(wait=True)


async def cockpit_camera(request):
  return await request.app["cockpit_camera_preview"](request)


def register(app: web.Application) -> None:
  app.cleanup_ctx.append(cockpit_camera_context)
  app.router.add_get("/api/cockpit/camera/{lens:wide|road}", cockpit_camera)
  app.router.add_post("/stream", proxy_stream)
