"""The indicator arrows on the cockpit map: they only light the lamps, and show who signals or why nobody does.

selfdrive/car/nav_signal.py decides. The lamps of a press stay out of carState, so it starts no lane change and no turn.
"""
import asyncio
import json
import time

from aiohttp import web

from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page, unavailable_reason

STATUS = "customReservedRawData2"
FRESH = 1.  # s, sent at 10 Hz
SIDES = ("left", "right", "")


class Status:
  """The last report of the car process. Without the indicator output of the car there is none"""
  def __init__(self):
    self.sock, self.value, self.at = None, None, 0.

  def read(self):
    try:
      import openpilot.cereal.messaging as messaging
      if self.sock is None:
        self.sock = messaging.sub_sock(STATUS, conflate=True)
      message = messaging.recv_one_or_none(self.sock)
      if message is not None:
        self.value, self.at = json.loads(bytes(message.customReservedRawData2)), message.logMonoTime * 1e-9
    except Exception:
      self.value = None
    return self.value if isinstance(self.value, dict) and 0 <= time.monotonic() - self.at < FRESH else None


class Press:
  """The page repeats a press as long as it lasts. The car process switches off without that"""
  def __init__(self):
    self.id, self.side, self.lock = 0, "", asyncio.Lock()

  async def set(self, params, data):
    async with self.lock:
      if "repeat" in data:
        if not self.side or data["repeat"] != self.id:  # another screen or a later press goes before
          return 0
      elif data.get("side") in SIDES:
        self.id, self.side = max(time.time_ns() // 1_000_000, self.id + 1), data["side"]
      else:
        raise ValueError("side")
      await asyncio.to_thread(params.put, "Ev6PhoneSignal", {"side": self.side, "id": self.id, "time": time.monotonic()})
      return self.id


STATE, PRESS = web.AppKey("signal_status", Status), web.AppKey("signal_press", Press)


def answer(body, status=200):
  return web.json_response(body, status=status, headers={"Cache-Control": "no-store"})


async def body_of(request):
  require_own_page(request)
  try:
    data = await request.json()
  except ValueError:
    data = None
  if not isinstance(data, dict):
    raise web.HTTPBadRequest()
  return data


async def signals(request):
  value = request.app[STATE].read()
  body = {"ok": True, "supported": value is not None, "signals": value}
  if value is None and "why" in request.query:
    body["reason"] = unavailable_reason(request.app.get("params")) or "controller_state_unavailable"
  return answer(body)


async def press(request):
  data = await body_of(request)
  params = request.app.get("params")
  if data.get("side") != "" and (params is None or request.app[STATE].read() is None):
    return answer({"ok": False, "reason": "spas_not_active"}, 409)
  try:
    return answer({"ok": True, "id": await request.app[PRESS].set(params, data)})
  except ValueError:
    raise web.HTTPBadRequest() from None


async def automatic(request):
  data = await body_of(request)
  params = request.app.get("params")
  if type(data.get("on")) is not bool:
    raise web.HTTPBadRequest()
  if params is None:
    return answer({"ok": False, "reason": "controller_state_unavailable"}, 409)
  await asyncio.to_thread(params.put_bool, "Ev6NavSignal", data["on"])
  return answer({"ok": True, "on": data["on"]})


def register(app):
  app[STATE], app[PRESS] = Status(), Press()
  app.router.add_get("/api/hyundai/signals", signals)
  app.router.add_post("/api/hyundai/signals/press", press)
  app.router.add_post("/api/hyundai/signals/automatic", automatic)
