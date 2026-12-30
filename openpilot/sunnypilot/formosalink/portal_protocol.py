"""Wire format of the owner's portal: parking places, destinations and settings. Free of openpilot imports, shared with the server.

The device asks every few seconds. The server answers what the owner wants to see and at most one thing to do.
"""
import base64
import hashlib
import json
import math
import re
import uuid

from openpilot.sunnypilot.formosalink.media_protocol import jpeg_size

PURPOSE = "portal"
MAX_PORTAL_BYTES = 400_000
FRESH_SECONDS = 12     # after a report the device counts as reachable
SETTING_TTL = 20       # s, a setting is never changed later than this, nor anything else that needs a parked car
NAVIGATION_TTL = 7200  # s, a destination waits this long for the car to be switched on
STYLES = ("fast", "free", "short")
ROUTE_STATES = ("idle", "searching", "ready", "no_route", "no_data", "arrived")
REASONS = {"applied", "expired", "not_parked", "local_disabled", "conflict", "unknown_setting", "invalid_value", "failed", "replaced", "partial"}
MAX_PARKINGS = 20
MAX_STOPS = 5
MAX_TRIPS, MAX_PATH = 3, 400  # trips in one report, points of one trip
GUARD_LEVELS = (0, 1, 2, 3)  # off, close by only, normal, sensitive
GUARD_STATES = ("off", "driving", "waiting", "armed", "low_power", "no_camera")
MAINTENANCE = ("idle", "updating", "current", "rebooting", "failed")
ACTIONS = ("update", "reboot")
MAX_RESTORE = 600
MAX_GUARD_BYTES, MAX_SHOTS, MAX_SHOT = 3_200_000, 44, 90_000
GUARD_PURPOSE = "guard"
POWERTRAINS = ("electric", "hybrid", "fuel", "unknown")
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,95}")
HASH = re.compile(r"[0-9a-f]{64}")


def digest(value):
  return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode()).hexdigest()


def number(value, low, high):
  if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
    raise ValueError("invalid number")
  return value


def text(value, longest):
  if not isinstance(value, str) or len(value) > longest or not value.isprintable():
    raise ValueError("invalid text")
  return value


def place(value):
  """A clean {latitude, longitude, place_name}."""
  if not isinstance(value, dict):
    raise ValueError("invalid place")
  lat, lon = number(value.get("latitude"), -85, 85), number(value.get("longitude"), -180, 180)
  if not lat and not lon:
    raise ValueError("invalid place")
  return {"latitude": round(float(lat), 6), "longitude": round(float(lon), 6), "place_name": text(value.get("place_name", ""), 200)}


def spot(value):
  """Where the car is or was: {latitude, longitude, bearing or None}."""
  if not isinstance(value, dict):
    raise ValueError("invalid position")
  bearing = value.get("bearing")
  point = place({"latitude": value.get("latitude"), "longitude": value.get("longitude")})
  return {"latitude": point["latitude"], "longitude": point["longitude"], "bearing": None if bearing is None else round(number(bearing, -360, 360) % 360, 1)}


def stops(value):
  if not isinstance(value, list) or len(value) > MAX_STOPS:
    raise ValueError("invalid stops")
  return [place(s) for s in value]


def percent(value):
  return None if value is None else round(number(value, 0, 100), 1)


def trip(value):
  """One finished drive. path: [[latitude, longitude], ...], empty without a position."""
  exact(value, ("id", "started_at", "ended_at", "moving_s", "driven_m", "assisted_m", "takeovers", "max_kph", "level_start", "level_end", "path"))
  started, ended = round(number(value["started_at"], 1.6e9, 1e10)), round(number(value["ended_at"], 1.6e9, 1e10))
  driven = round(number(value["driven_m"], 0, 5e6))
  if ended < started or not isinstance(value["path"], list) or len(value["path"]) > MAX_PATH:
    raise ValueError("invalid trip")
  path = []
  for point in value["path"]:
    if not isinstance(point, list) or len(point) != 2:
      raise ValueError("invalid path")
    path.append([round(float(number(point[0], -85, 85)), 5), round(float(number(point[1], -180, 180)), 5)])
  return {"id": str(uuid.UUID(value["id"])), "started_at": started, "ended_at": ended, "moving_s": round(number(value["moving_s"], 0, 1e6)), "driven_m": driven,
          "assisted_m": min(driven, round(number(value["assisted_m"], 0, 5e6))), "takeovers": round(number(value["takeovers"], 0, 1e5)), "max_kph": round(number(value["max_kph"], 0, 400)),
          "level_start": percent(value["level_start"]), "level_end": percent(value["level_end"]), "path": path}


def energy(value):
  """at_start: the level was read when the car was switched on, driven_km ago."""
  exact(value, ("powertrain", "level", "at_start", "driven_km"))
  if value["powertrain"] not in POWERTRAINS or type(value["at_start"]) is not bool:
    raise ValueError("invalid energy")
  return {"powertrain": value["powertrain"], "level": percent(value["level"]), "at_start": value["at_start"], "driven_km": round(number(value["driven_km"], 0, 1e5), 1)}


def guard(value):
  exact(value, ("level", "state"))
  if type(value["level"]) is not int or value["level"] not in GUARD_LEVELS or value["state"] not in GUARD_STATES:
    raise ValueError("invalid guard state")
  return value


def guard_event(value):
  """Something moved at the parked car. shots: small pictures of both cameras with their time in ms from the start."""
  exact(value, ("version", "id", "at", "camera", "shots"))
  if value["version"] != 1 or value["camera"] not in ("wide-road", "driver") or not isinstance(value["shots"], list) or not 1 <= len(value["shots"]) <= MAX_SHOTS:
    raise ValueError("invalid guard event")
  shots = []
  for shot in value["shots"]:
    exact(shot, ("camera", "ms", "jpeg"))
    if shot["camera"] not in ("wide-road", "driver") or not isinstance(shot["jpeg"], str) or len(shot["jpeg"]) > MAX_SHOT * 4 // 3 + 4:
      raise ValueError("invalid picture")
    data = base64.b64decode(shot["jpeg"], validate=True)
    width, height = jpeg_size(data)
    if len(data) > MAX_SHOT or not 1 <= width <= 1280 or not 1 <= height <= 960:
      raise ValueError("invalid picture")
    shots.append({"camera": shot["camera"], "ms": round(number(shot["ms"], 0, 60_000)), "data": data})
  return {"id": str(uuid.UUID(value["id"])), "at": round(number(value["at"], 1.6e9, 1e10)), "camera": value["camera"], "shots": shots}


def exact(value, keys):
  if not isinstance(value, dict) or set(value) != set(keys):
    raise ValueError("unexpected fields")
  return value


def scalar(value):
  if type(value) in (int, float):
    return number(value, -1e9, 1e9)
  return value if type(value) is bool else text(value, 200)


def labels(value):
  exact(value, ("zh-TW", "en"))
  for item in value.values():
    if not isinstance(item, str) or len(item) > 2000:
      raise ValueError("invalid label")
  return value


def validate_catalog(value):
  """{'items': settings by name, 'menu': [category {label, groups: [{label, names}]}]}"""
  exact(value, ("items", "menu"))
  if not isinstance(value["items"], dict) or len(value["items"]) > 600 or not isinstance(value["menu"], list) or len(value["menu"]) > 40:
    raise ValueError("invalid catalog")
  for name, item in value["items"].items():
    exact(item, ("title", "descr", "min", "max", "default", "unit", "options", "control", "risk", "display"))
    if not NAME.fullmatch(name):
      raise ValueError("invalid setting name")
    labels(item["title"])
    labels(item["descr"])
    scalar(item["default"])
    for key in ("min", "max", "unit"):
      if item[key] is not None:
        number(item[key], -1e9, 1e9)
    for key in ("control", "risk", "display"):
      if item[key] is not None:
        text(item[key], 40)
    if item["options"] is not None:
      exact(item["options"], ("zh-TW", "en"))
      for words in item["options"].values():
        if not isinstance(words, list) or len(words) > 64:
          raise ValueError("invalid options")
        for word in words:
          text(word, 200)
  for category in value["menu"]:
    exact(category, ("label", "groups"))
    labels(category["label"])
    if not isinstance(category["groups"], list) or len(category["groups"]) > 60:
      raise ValueError("invalid menu")
    for group in category["groups"]:
      exact(group, ("label", "names"))
      labels(group["label"])
      if not isinstance(group["names"], list) or len(group["names"]) > 300 or any(name not in value["items"] for name in group["names"]):
        raise ValueError("invalid menu")
  return value


def validate_values(value):
  if not isinstance(value, dict) or len(value) > 600:
    raise ValueError("invalid values")
  for name, item in value.items():
    if not isinstance(name, str) or not NAME.fullmatch(name):
      raise ValueError("invalid setting name")
    scalar(item)
  return value


def validate_report(value):
  """What a device sends. Raises ValueError."""
  second = isinstance(value, dict) and value.get("version") == 2
  exact(value, ("version", "parked", "editable", "parkings", "position", "navigation", "have", "catalog", "values", "receipts", *(("trips", "energy", "guard", "maintenance") if second else ())))
  if type(value["version"]) is not int or value["version"] not in (1, 2) or type(value["parked"]) is not bool or type(value["editable"]) is not bool or value["editable"] and not value["parked"]:
    raise ValueError("invalid report")
  if not isinstance(value["parkings"], list) or len(value["parkings"]) > MAX_PARKINGS:
    raise ValueError("invalid parkings")
  parkings = []
  for row in value["parkings"]:
    exact(row, ("id", "latitude", "longitude", "bearing", "fix_age_s", "parked_at"))
    parkings.append({"id": str(uuid.UUID(row["id"])), **spot(row), "fix_age_s": round(number(row["fix_age_s"], 0, 1e6)), "parked_at": round(number(row["parked_at"], 1.6e9, 1e10))})
  navigation = value["navigation"]
  if navigation is not None:
    exact(navigation, ("destination", "state", *(("stops", "route", "remaining_m", "remaining_s") if second else ())))
    if navigation["state"] not in ROUTE_STATES:
      raise ValueError("invalid route state")
    if second and navigation["route"] not in STYLES:
      raise ValueError("invalid route")
    left = {k: None if navigation.get(k) is None else round(number(navigation[k], 0, 1e8)) for k in ("remaining_m", "remaining_s")}
    navigation = {"destination": None if navigation["destination"] is None else place(navigation["destination"]), "state": navigation["state"],
                  "stops": stops(navigation.get("stops", [])), "route": navigation.get("route", "fast"), **left}
  if second and (not isinstance(value["trips"], list) or len(value["trips"]) > MAX_TRIPS):
    raise ValueError("invalid trips")
  if second and value["maintenance"] not in MAINTENANCE:
    raise ValueError("invalid maintenance")
  exact(value["have"], ("catalog", "values"))
  if any(h is not None and (not isinstance(h, str) or not HASH.fullmatch(h)) for h in value["have"].values()):
    raise ValueError("invalid settings hash")
  for key, check in (("catalog", validate_catalog), ("values", validate_values)):
    if value[key] is not None and digest(check(value[key])) != value["have"][key]:
      raise ValueError("settings hash mismatch")
  if not isinstance(value["receipts"], list) or len(value["receipts"]) > 32:
    raise ValueError("invalid receipts")
  for row in value["receipts"]:
    exact(row, ("id", "status", "reason"))
    uuid.UUID(row["id"])
    if row["status"] not in ("applied", "rejected") or row["reason"] not in REASONS:
      raise ValueError("invalid receipt")
  return {**value, "parkings": parkings, "position": None if value["position"] is None else spot(value["position"]), "navigation": navigation,
          "trips": [trip(t) for t in value["trips"]] if second else [], "energy": energy(value["energy"]) if second and value["energy"] is not None else None,
          "guard": guard(value["guard"]) if second and value["guard"] is not None else None, "maintenance": value["maintenance"] if second else "idle"}


def validate_command(value, now):
  """What a device is asked to do. Raises ValueError."""
  exact(value, ("id", "kind", "expires_at", "data"))
  uuid.UUID(value["id"])
  number(value["expires_at"], 1.6e9, 1e10)
  data, kind = value["data"], value["kind"]
  if kind == "navigate":
    exact(data, ("latitude", "longitude", "place_name", "route", *(("stops",) if "stops" in data else ())))
    if data["route"] not in STYLES:
      raise ValueError("invalid route")
    data = {**place(data), "route": data["route"], "stops": stops(data.get("stops", []))}
  elif kind == "stop":
    exact(data, ())
  elif kind == "set":
    exact(data, ("name", "value", "expected"))
    if not isinstance(data["name"], str) or not NAME.fullmatch(data["name"]):
      raise ValueError("invalid setting name")
    scalar(data["value"])
    scalar(data["expected"])
  elif kind == "restore":
    exact(data, ("values",))
    if not data["values"] or len(validate_values(data["values"])) > MAX_RESTORE:
      raise ValueError("invalid values")
  elif kind == "guard":
    exact(data, ("level",))
    guard({"level": data["level"], "state": "off"})
  elif kind == "maintain":
    if exact(data, ("action",))["action"] not in ACTIONS:
      raise ValueError("unknown action")
  else:
    raise ValueError("unknown command")
  longest = NAVIGATION_TTL if kind in ("navigate", "stop", "guard") else SETTING_TTL
  return {"id": value["id"], "kind": kind, "remaining": min(longest, value["expires_at"] - now), "data": data}


def setting_value(item, value):
  """The value in the type and range of the setting, or ValueError. Numbers are never moved to the nearest allowed one."""
  if isinstance(item["default"], str):
    return text(value, 200)
  if type(value) is bool:
    value = int(value)
  number(value, -1e9 if item["min"] is None else item["min"], 1e9 if item["max"] is None else item["max"])
  if all(type(item[key]) in (int, type(None)) for key in ("min", "max", "default", "unit")):
    if value != int(value):
      raise ValueError("whole number expected")
    return int(value)
  return value
