"""What a paired car tells the maintainer's fleet overview. Shared by the device and the server.

No place, VIN, dongle ID, serial number, network name or picture has a field here, so none can be sent or shown by mistake.
"""
import re

PURPOSE = "fleet"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,95}")
CAR = re.compile(r"[A-Z][A-Z0-9_]{1,59}")
FAULTS = ("car_unrecognized", "auto_update", "update", "too_hot", "recalibration", "driver_camera", "excessive_actuation")
MAX_RECOMMENDED = 64
# Takeovers, only of cars whose owner agreed to it: how often, never when or where. Speeds in bands of 30 km/h.
WHAT, REASONS, BANDS, MAX_TAKEOVERS = ("brake", "steer", "off"), ("lane", "brake", "turn", "other", "fine"), 4, 250
VERSION = re.compile(r"[0-9a-f]{7}")
CLIP = re.compile(r"takeover-([0-9a-f]{12})-(lane|brake|turn|other)-(brake|steer)-([0-9]{1,3})-([0-9]{1,2})-([0-9a-f]{7}|unknown)\.zst")
# Settings that must never leave a car, whatever a later version puts on the settings page.
PRIVATE = re.compile(r"token|passw|secret|apikey|api_key|webhook|ssid|wifi|(?-i:Vin|VIN)(?![a-z])|dongle|serial|github|ssh|imei|iccid|url|gps|latitude|longitude|address|email|destination|sharedkey|privatekey", re.I)


def private(name):
  return PRIVATE.search(name) is not None


def exact(value, keys):
  if not isinstance(value, dict) or set(value) != set(keys):
    raise ValueError("unexpected fields")
  return value


def validate_takeovers(rows):
  """[[version or None, what, reason or None, speed band, how many], ...]"""
  if not isinstance(rows, list) or len(rows) > MAX_TAKEOVERS:
    raise ValueError("invalid takeovers")
  for row in rows:
    if not isinstance(row, list) or len(row) != 5:
      raise ValueError("invalid takeovers")
    version, what, reason, band, count = row
    if version is not None and (not isinstance(version, str) or not VERSION.fullmatch(version)) or what not in WHAT or reason is not None and reason not in REASONS:
      raise ValueError("invalid takeovers")
    if type(band) is not int or not 0 <= band < BANDS or type(count) is not int or not 1 <= count <= 1000:
      raise ValueError("invalid takeovers")
  return rows


def validate_report(value):
  """{version, allowed, report: None or {car, recommended, faults, updated_at}}, from version 2 on also takeovers. Raises ValueError."""
  second = isinstance(value, dict) and value.get("version") == 2
  exact(value, ("version", "allowed", "report", *(("takeovers",) if second else ())))
  if type(value["version"]) is not int or value["version"] not in (1, 2) or type(value["allowed"]) is not bool:
    raise ValueError("invalid fleet report")
  if second and value["takeovers"] is not None:
    if not value["allowed"]:
      raise ValueError("report without permission")
    validate_takeovers(value["takeovers"])
  report = value["report"]
  if report is None:
    return value
  if not value["allowed"]:
    raise ValueError("report without permission")
  exact(report, ("car", "recommended", "faults", "updated_at"))
  if report["car"] is not None and (not isinstance(report["car"], str) or not CAR.fullmatch(report["car"])):
    raise ValueError("invalid car")
  wanted = report["recommended"]
  if wanted is not None:
    if not isinstance(wanted, dict) or len(wanted) > MAX_RECOMMENDED:
      raise ValueError("invalid recommendation")
    for name, setting in wanted.items():
      if not isinstance(name, str) or not NAME.fullmatch(name) or private(name) or type(setting) not in (bool, int) or not -10**9 <= setting <= 10**9:
        raise ValueError("invalid recommendation")
  if not isinstance(report["faults"], list) or len(set(map(str, report["faults"]))) != len(report["faults"]) or any(f not in FAULTS for f in report["faults"]):
    raise ValueError("invalid faults")
  if report["updated_at"] is not None and (type(report["updated_at"]) is not int or not 1_600_000_000 <= report["updated_at"] <= 10_000_000_000):
    raise ValueError("invalid update time")
  return value
