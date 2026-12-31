"""What a paired car tells the maintainer's fleet overview. Shared by the device and the server.

No place, VIN, dongle ID, serial number, network name or picture has a field here, so none can be sent or shown by mistake.
"""
import re

PURPOSE = "fleet"
NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,95}")
CAR = re.compile(r"[A-Z][A-Z0-9_]{1,59}")
FAULTS = ("car_unrecognized", "auto_update", "update", "too_hot", "recalibration", "driver_camera", "excessive_actuation")
MAX_RECOMMENDED = 64
# Settings that must never leave a car, whatever a later version puts on the settings page.
PRIVATE = re.compile(r"token|passw|secret|apikey|api_key|webhook|ssid|wifi|(?-i:Vin|VIN)(?![a-z])|dongle|serial|github|ssh|imei|iccid|url|gps|latitude|longitude|address|email|destination|sharedkey|privatekey", re.I)


def private(name):
  return PRIVATE.search(name) is not None


def exact(value, keys):
  if not isinstance(value, dict) or set(value) != set(keys):
    raise ValueError("unexpected fields")
  return value


def validate_report(value):
  """{version, allowed, report: None or {car, recommended, faults, updated_at}}. Raises ValueError."""
  exact(value, ("version", "allowed", "report"))
  if type(value["version"]) is not int or value["version"] != 1 or type(value["allowed"]) is not bool:
    raise ValueError("invalid fleet report")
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
