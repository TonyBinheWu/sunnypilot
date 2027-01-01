"""Messages of the rehearsal of moving the car by phone. Shared with the server and free of openpilot imports.

A rehearsal only: there is no message that moves a car, and the device answers with what it would do. How the messages travel does not
matter here, so that a direct connection (Bluetooth) can carry the same ones later.
"""
import re

PURPOSE = "remote-move"
SERVICE = "formosa-move-rehearsal-v1"
MAX_MESSAGE = 4096
MAX_RATE = 40  # messages of a phone in a second
WAYS = ("forward", "back")
STATES = ("none", "blocked", "locked", "ready", "moving", "stopped")
REASONS = ("released", "lost", "slow", "close", "sensors", "unsupported", "driving", "limit")
MAX_OBJECTS = 24
PIN, TOKEN = re.compile(r"[0-9]{6}"), re.compile(r"[0-9a-f]{32}")
REQUESTS = {"pin": {"pin"}, "resume": {"token"}, "here": {"tick"}, "hold": {"press", "seq", "tick", "way"}, "release": {"press"}, "lock": set()}
STATUS = {"type", "tick", "state", "way", "reason", "zones", "near", "radar", "blocked", "moved", "tries", "token", "delay", "result"}


def count(value):
  return type(value) is int and 0 <= value < 2**31


def validate_request(value):
  """What a phone may say."""
  if not isinstance(value, dict) or not isinstance(value.get("type"), str) or value["type"] not in REQUESTS or set(value) != REQUESTS[value["type"]] | {"type"}:
    raise ValueError("invalid request")
  for key, pattern in (("pin", PIN), ("token", TOKEN)):
    if key in value and not (isinstance(value[key], str) and pattern.fullmatch(value[key])):
      raise ValueError("invalid " + key)
  if any(key in value and not count(value[key]) for key in ("press", "seq", "tick")) or "way" in value and value["way"] not in WAYS:
    raise ValueError("invalid request value")
  return value


def validate_status(value):
  """What a device may answer. The server passes nothing else on."""
  if not isinstance(value, dict) or set(value) != STATUS or value["type"] != "status" or not count(value["tick"]) or value["state"] not in STATES:
    raise ValueError("invalid status")
  blocked = value["blocked"]
  if value["way"] not in (None, *WAYS) or not isinstance(blocked, dict) or set(blocked) != set(WAYS) or any(r not in (None, *REASONS) for r in (value["reason"], *blocked.values())):
    raise ValueError("invalid status value")
  zones, near, radar = value["zones"], value["near"], value["radar"]
  if zones is not None and not (isinstance(zones, list) and len(zones) == 6 and all(type(z) is int and 0 <= z <= 3 for z in zones)):
    raise ValueError("invalid zones")
  if not isinstance(near, list) or len(near) > 6 or any(type(z) is not int or not 0 <= z < 6 for z in near):
    raise ValueError("invalid zones")
  if radar is not None and not (isinstance(radar, list) and len(radar) <= MAX_OBJECTS and
                                all(isinstance(r, list) and len(r) == 3 and all(type(v) in (int, float) and abs(v) < 100 for v in r[:2]) and r[2] in (0, 1) for r in radar)):
    raise ValueError("invalid radar")
  if type(value["moved"]) not in (int, float) or not 0 <= value["moved"] <= 100 or not count(value["tries"]) or value["delay"] is not None and not count(value["delay"]):
    raise ValueError("invalid number")
  if value["token"] is not None and not (isinstance(value["token"], str) and TOKEN.fullmatch(value["token"])):
    raise ValueError("invalid token")
  result = value["result"]
  if result is not None and not (isinstance(result, dict) and set(result) == {"presses", "delay", "worst", "lost", "noticed"} and all(v is None or count(v) for v in result.values())):
    raise ValueError("invalid result")
  return value
