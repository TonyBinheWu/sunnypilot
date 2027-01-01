"""Hyundai/Kia indicator buttons of the local settings page: a confirmed test while parked, seven flashes while driving."""
import asyncio
import time
from urllib.parse import urlsplit

from aiohttp import web

from openpilot.selfdrive.car.drive_indicator import PATIENT
from openpilot.selfdrive.car.parked_indicator import ACCEPT_WINDOW, DURATION, FLASH_COUNT, ROOT
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json


def unavailable_reason(params):
  if params is None:
    return "controller_state_unavailable"
  if params.get_bool("IsOffroad") or params.get_bool("ForceOffroadObserver"):
    return "offroad"
  data = params.get("CarParams")
  if not data:
    return "controller_state_unavailable"
  from openpilot.cereal import car
  from opendbc.car.hyundai.values import HyundaiFlags, HyundaiSafetyFlags
  with car.CarParams.from_bytes(data) as cp:
    if cp.passive or cp.dashcamOnly:
      return "passive"
    if cp.brand != "hyundai" or cp.flags & HyundaiFlags.ENABLE_BLINKERS:
      return "spas_test_unavailable"
    kick = bool(cp.flags & HyundaiFlags.CANFD_BLINKER_KICK)
    if params.get_bool("CanfdBlinkerKick"):
      mode = params.get_int("CanfdBlinkerKickMode")
      if not kick and params.get_int("HyundaiCameraSCC") <= 0:
        return "harness_required"
      if mode not in (0, 1) or (mode == 1 and cp.carFingerprint != "KIA_EV6"):
        return "send_mode_unsupported"
      if kick and mode != any(c.safetyParam & HyundaiSafetyFlags.CANFD_SPAS_PIGGYBACK for c in cp.safetyConfigs):
        return "restart_required"
    if kick != params.get_bool("CanfdBlinkerKick"):
      return "spas_not_active"
    if not cp.flags & HyundaiFlags.CANFD_SPAS_BLINKERS:
      return "spas_setting_off" if not params.get_bool("CanfdBlinkerControl") else "spas_not_active"
  return None


def drive_state(now):
  """The last press while driving: whether it still runs, the flashes so far and why it ended."""
  value = read_json(ROOT / "drive.json", {})
  if not isinstance(value, dict) or type(value.get("stamp")) not in (int, float) or not 0 <= now - value["stamp"] < PATIENT + 5:
    return {"active": False}
  return {"active": value.get("done") is not True, **{key: value.get(key) for key in ("side", "flashes", "changing", "reason", "untilChanged", "auto")}}


async def indicator_state(request):
  return web.json_response({"ok": True, **drive_state(time.monotonic())}, headers={"Cache-Control": "no-store"})


def require_own_page(request):
  origin = urlsplit(request.headers.get("Origin", ""))
  if origin.netloc != request.host or origin.scheme != request.scheme or request.headers.get("Sec-Fetch-Site") == "cross-site":
    raise web.HTTPForbidden()
  if request.content_type != "application/json":
    raise web.HTTPUnsupportedMediaType()


async def parked_indicator(request):
  require_own_page(request)
  side = request.match_info["side"]
  reason = unavailable_reason(request.app.get("params"))
  if reason:
    return web.json_response({"ok": False, "reason": reason}, status=409)
  stamp = time.monotonic()
  previous = read_json(ROOT / "request.json", {})
  pause = .4 if drive_state(stamp)["active"] else 1  # turning it off has to be quick
  if isinstance(previous, dict) and stamp - previous.get("stamp", 0) < pause:
    return web.json_response({"ok": False, "reason": "busy"}, status=409)
  atomic_json(ROOT / "request.json", {"stamp": stamp, "side": side})
  for _ in range(round(ACCEPT_WINDOW / .05) + 2):
    await asyncio.sleep(.05)
    receipt = read_json(ROOT / "reply.json", {})
    if isinstance(receipt, dict) and receipt.get("stamp") == stamp:
      if receipt.get("accepted") is True and receipt.get("mode") in ("drive", "off"):
        return web.json_response({"ok": True, "mode": receipt["mode"]})
      if receipt.get("accepted") is True:
        while time.monotonic() < stamp + DURATION + .5:
          lamp = read_json(ROOT / "lamp.json", {})
          if isinstance(lamp, dict) and lamp.get("stamp") == stamp:
            if lamp.get("observed") is True and lamp.get("flashes") == FLASH_COUNT:
              if lamp.get("stockRestored") is not True:
                return web.json_response({"ok": False, "reason": "restore_unconfirmed", "flashes": FLASH_COUNT}, status=409)
              return web.json_response({"ok": True, "lampObserved": True, "stockRestored": True, "flashes": FLASH_COUNT})
            return web.json_response({"ok": False, "reason": lamp.get("reason") or "lamp_feedback_missing", "flashes": lamp.get("flashes")}, status=409)
          await asyncio.sleep(.1)
        return web.json_response({"ok": False, "reason": "lamp_feedback_missing"}, status=504)
      details = {key: receipt[key] for key in ("testSetting", "gear") if key in receipt}
      return web.json_response({"ok": False, "reason": receipt.get("reason") or "controller_rejected", **details}, status=409)
  return web.json_response({"ok": False, "reason": "unconfirmed"}, status=503)
