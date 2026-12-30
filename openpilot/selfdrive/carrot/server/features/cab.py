"""What the cockpit home keeps on the device: the drivers with their layouts, and the place where the car was parked.

A layout only says what a screen shows and where. The parked place is off until it is turned on and deleted when it is turned off.
"""
import asyncio
import json
import math
from pathlib import Path
import re
import threading
import time
import uuid

from aiohttp import web

from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
from ..config import CARROT_DATA_DIR

MAX_DRIVERS = 8
MAX_LAYOUT = 8192  # bytes
DRIVER_ID = re.compile(r"[0-9a-f]{12}")
CLOCK_SET = 1735689600  # before 2025 the device does not know the time yet


def _name(value) -> str:
  name = " ".join(str(value if isinstance(value, str) else "").split())[:24]
  if not name:
    raise ValueError("name")
  return name


def _layout(value) -> dict:
  if not isinstance(value, dict) or len(json.dumps(value, ensure_ascii=False).encode()) > MAX_LAYOUT:
    raise ValueError("layout")
  return value


class Drivers:
  def __init__(self, path):
    self.path, self.lock = Path(path), threading.Lock()

  def read(self) -> list[dict]:
    value = read_json(self.path, {})
    rows = value.get("drivers") if isinstance(value, dict) else None
    return [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str) and DRIVER_ID.fullmatch(r["id"]) and
            isinstance(r.get("name"), str) and isinstance(r.get("layout"), dict)][:MAX_DRIVERS] if isinstance(rows, list) else []

  def change(self, body) -> dict | None:
    """Add, rename, save the layout of, or remove one driver."""
    action = body.get("action")
    with self.lock:
      rows = self.read()
      row = next((r for r in rows if r["id"] == body.get("id")), None)
      if action == "add":
        if len(rows) >= MAX_DRIVERS:
          raise ValueError("full")
        row = {"id": uuid.uuid4().hex[:12], "name": _name(body.get("name")), "layout": _layout(body.get("layout"))}
        rows.append(row)
      elif row is None:
        raise LookupError
      elif action == "rename":
        row["name"] = _name(body.get("name"))
      elif action == "layout":
        row["layout"] = _layout(body.get("layout"))
      elif action == "remove":
        rows.remove(row)
      else:
        raise ValueError("action")
      atomic_json(self.path, {"version": 1, "drivers": rows})
      return row


class ParkedPlace:
  """Written once when the car is turned off, from the last GPS position. Never sent anywhere."""
  def __init__(self, path, position, clock=time.time):  # noqa: TID251 - shown to the driver as a time of day
    self.path, self.position, self.clock, self.lock = Path(path), position, clock, threading.Lock()

  def read(self) -> dict:
    value = read_json(self.path, {})
    value = value if isinstance(value, dict) else {}
    place = value.get("place")
    good = isinstance(place, dict) and all(type(place.get(k)) in (int, float) and math.isfinite(place[k]) for k in ("latitude", "longitude", "time"))
    return {"on": value.get("on") is True, "place": place if good and value.get("on") is True else None}

  def turn(self, on: bool) -> dict:
    with self.lock:
      if on:
        atomic_json(self.path, {"on": True, "place": self.read()["place"]})
      else:
        self.path.unlink(missing_ok=True)
      return self.read()

  def parked(self) -> None:
    with self.lock:
      if not self.read()["on"]:
        return
      found, now = self.position(), self.clock()
      if found is None:
        return  # rather the older place with its time than none
      atomic_json(self.path, {"on": True, "place": {"latitude": round(found[0], 6), "longitude": round(found[1], 6),
                                                     "time": now if now > CLOCK_SET else 0}})


def live_position():
  """Only a position of this drive. The one kept over a restart can be from anywhere."""
  from openpilot.common.params import Params
  try:
    value = Params("/dev/shm/params").get("LastGPSPosition")
    value = value if isinstance(value, dict) else json.loads(value)
    lat, lon = float(value["latitude"]), float(value["longitude"])
  except (ValueError, KeyError, TypeError):
    return None
  return (lat, lon) if math.isfinite(lat) and math.isfinite(lon) and abs(lat) <= 85 and abs(lon) <= 180 and (lat or lon) else None


async def _body(request) -> dict:
  if request.content_type != "application/json":  # a page of another site cannot send this without asking
    raise web.HTTPUnsupportedMediaType()
  try:
    body = await request.json()
  except ValueError:
    body = None
  if not isinstance(body, dict):
    raise web.HTTPBadRequest()
  return body


def _answer(value: dict, status=200) -> web.Response:
  return web.json_response({"ok": status == 200, **value}, status=status, headers={"Cache-Control": "no-store"})


async def api_drivers(request):
  return _answer({"drivers": await asyncio.to_thread(request.app["cab_drivers"].read), "limit": MAX_DRIVERS})


async def api_change_driver(request):
  body = await _body(request)
  try:
    row = await asyncio.to_thread(request.app["cab_drivers"].change, body)
  except LookupError:
    return _answer({"error": "missing"}, 404)
  except ValueError as error:
    return _answer({"error": str(error)}, 409 if str(error) == "full" else 400)
  except OSError:
    return _answer({"error": "storage"}, 507)
  return _answer({"driver": row, "drivers": await asyncio.to_thread(request.app["cab_drivers"].read)})


async def api_parked(request):
  return _answer(await asyncio.to_thread(request.app["cab_parked"].read))


async def api_turn_parked(request):
  on = (await _body(request)).get("on")
  if type(on) is not bool:
    raise web.HTTPBadRequest()
  try:
    return _answer(await asyncio.to_thread(request.app["cab_parked"].turn, on))
  except OSError:
    return _answer({"error": "storage"}, 507)


def graphics_card(now=None):
  """Temperature of the external graphics card as its own process measures it, or None. Asking keeps that measurement going for a few seconds."""
  from openpilot.selfdrive.modeld.gpu_workload import ROOT, WATCH
  now = time.monotonic() if now is None else now
  try:
    WATCH.touch()
    row = json.loads((ROOT / 'carrot-gpu-work-primary.json').read_text())
    temp = row.get('hotspot_c')
    if type(temp) in (int, float) and 0 < temp < 150 and 0 <= now - row['at'] < 15:
      return {'temp': temp, 'busy': row.get('worker_busy')}
  except (OSError, ValueError, KeyError, TypeError, AttributeError):
    pass
  return None


def register(app: web.Application) -> None:
  root = Path(CARROT_DATA_DIR)
  app["cab_drivers"] = Drivers(root / "cab_drivers.json")
  app["cab_parked"] = ParkedPlace(root / "cab_parked.json", live_position)
  app["vehicle_info"].on_parked.append(app["cab_parked"].parked)
  app.router.add_get("/api/cab/drivers", api_drivers)
  app.router.add_post("/api/cab/drivers", api_change_driver)
  app.router.add_get("/api/cab/parked", api_parked)
  app.router.add_post("/api/cab/parked", api_turn_parked)

  async def api_gpu(_request):
    return web.json_response({"ok": True, "gpu": await asyncio.to_thread(graphics_card)}, headers={"Cache-Control": "no-store"})
  app.router.add_get("/api/cab/gpu", api_gpu)
