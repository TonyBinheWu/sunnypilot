"""Wire format of the owner's portal: parking places, destinations and settings. Free of openpilot imports, shared with the server.

The device asks every few seconds. The server answers what the owner wants to see and at most one thing to do.
"""
import hashlib
import json
import math
import re
import uuid

PURPOSE = "portal"
MAX_PORTAL_BYTES = 400_000
FRESH_SECONDS = 12     # after a report the device counts as reachable
SETTING_TTL = 20       # s, a setting is never changed later than this
NAVIGATION_TTL = 7200  # s, a destination waits this long for the car to be switched on
STYLES = ("fast", "free", "short")
ROUTE_STATES = ("idle", "searching", "ready", "no_route", "no_data", "arrived")
REASONS = {"applied", "expired", "not_parked", "local_disabled", "conflict", "unknown_setting", "invalid_value", "failed", "replaced"}
MAX_PARKINGS = 20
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
  exact(value, ("version", "parked", "editable", "parkings", "position", "navigation", "have", "catalog", "values", "receipts"))
  if value["version"] != 1 or type(value["version"]) is not int or type(value["parked"]) is not bool or type(value["editable"]) is not bool or value["editable"] and not value["parked"]:
    raise ValueError("invalid report")
  if not isinstance(value["parkings"], list) or len(value["parkings"]) > MAX_PARKINGS:
    raise ValueError("invalid parkings")
  parkings = []
  for row in value["parkings"]:
    exact(row, ("id", "latitude", "longitude", "bearing", "fix_age_s", "parked_at"))
    parkings.append({"id": str(uuid.UUID(row["id"])), **spot(row), "fix_age_s": round(number(row["fix_age_s"], 0, 1e6)), "parked_at": round(number(row["parked_at"], 1.6e9, 1e10))})
  navigation = value["navigation"]
  if navigation is not None:
    exact(navigation, ("destination", "state"))
    if navigation["state"] not in ROUTE_STATES:
      raise ValueError("invalid route state")
    navigation = {"destination": None if navigation["destination"] is None else place(navigation["destination"]), "state": navigation["state"]}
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
  return {**value, "parkings": parkings, "position": None if value["position"] is None else spot(value["position"]), "navigation": navigation}


def validate_command(value, now):
  """What a device is asked to do. Raises ValueError."""
  exact(value, ("id", "kind", "expires_at", "data"))
  uuid.UUID(value["id"])
  number(value["expires_at"], 1.6e9, 1e10)
  data, kind = value["data"], value["kind"]
  if kind == "navigate":
    exact(data, ("latitude", "longitude", "place_name", "route"))
    if data["route"] not in STYLES:
      raise ValueError("invalid route")
    data = {**place(data), "route": data["route"]}
  elif kind == "stop":
    exact(data, ())
  elif kind == "set":
    exact(data, ("name", "value", "expected"))
    if not isinstance(data["name"], str) or not NAME.fullmatch(data["name"]):
      raise ValueError("invalid setting name")
    scalar(data["value"])
    scalar(data["expected"])
  else:
    raise ValueError("unknown command")
  longest = SETTING_TTL if kind == "set" else NAVIGATION_TTL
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
