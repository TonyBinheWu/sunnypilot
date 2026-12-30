"""The device's side of the owner's portal: where the car was parked, destinations from the website, and settings to look at or change.

Positions leave the device only after the owner has switched the parking record on. A setting is changed only while the car is parked with the
ignition off and the remote web page is allowed on the device. Destinations use the same local page as the cockpit, nothing here drives the car.
"""
from collections import deque
import json
import logging
import os
from pathlib import Path
import threading
import time
import uuid

from openpilot.sunnypilot.formosalink.portal_protocol import (
  MAX_PARKINGS, MAX_PORTAL_BYTES, PURPOSE, digest, exact, place, setting_value, spot, validate_command,
)

LOCAL = "http://127.0.0.1:7000"
DRIVING, PARKED = 3., 5.  # s between two reports
SAVE_DRIVE = 60.          # s, a device that loses power with the ignition still knows roughly where it stopped
SETTINGS_AGE = 15.        # s
ROUTE_STATES = {"idle", "searching", "ready", "no_route", "no_data", "arrived"}
log = logging.getLogger("formosalink-portal")


def words(node, zh, en):
  return {"zh-TW": str(node.get(zh) or node.get(en) or "")[:2000], "en": str(node.get(en) or node.get(zh) or "")[:2000]}


def make_catalog(settings):
  """The local settings page's catalog without what the website does not need."""
  items = {}
  for rows in settings["items_by_group"].values():
    for p in rows:
      if not p.get("name") or p.get("default") is None:
        continue
      options = p.get("options")
      if isinstance(options, dict):
        options = {"zh-TW": [str(x) for x in options.get("zh-tw") or options.get("en") or []], "en": [str(x) for x in options.get("en") or []]}
      items[p["name"]] = {"title": words(p, "ttitle", "etitle"), "descr": words(p, "tdescr", "edescr"), "min": p.get("min"), "max": p.get("max"), "default": p["default"],
                          "unit": p.get("unit"), "options": options if isinstance(options, dict) else None, "control": p.get("control"), "risk": p.get("risk"), "display": p.get("display_unit")}
  menu = []
  for category in settings.get("categories") or []:
    groups = []
    for group in category.get("groups", []):
      names = list(dict.fromkeys(name for section in group.get("sections", []) for name in section.get("items", []) if name in items))
      if names:
        groups.append({"label": words(group, "zh-tw", "en"), "names": names})
    if groups:
      menu.append({"label": words(category, "zh-tw", "en"), "groups": groups})
  return {"items": items, "menu": menu}


class LocalPage:
  """The device's own page, which already checks, stores and records everything it is told."""
  def __init__(self, session, origin=LOCAL):
    self.session, self.origin = session, origin

  def ask(self, method, path, **body):
    response = self.session.request(method, self.origin + path, json=body or None, headers={"Origin": self.origin}, timeout=6)
    response.raise_for_status()
    return response.json()

  def settings(self):
    return self.ask("GET", "/api/settings")

  def values(self, names):
    return self.ask("GET", "/api/params_bulk?names=" + ",".join(names))["values"]

  def set(self, name, value):
    return self.ask("POST", "/api/param_set", name=name, value=value, source="web_ui")["value"]

  def destination(self):
    return self.ask("GET", "/api/navigation/destination")

  def go(self, data):
    self.ask("POST", "/api/navigation/destination", **data)

  def stop(self):
    self.ask("DELETE", "/api/navigation/destination")


class Memory:
  """What must survive a restart: parkings that are not sent yet and the last place of an unfinished drive."""
  def __init__(self, path):
    self.path = Path(path)
    self.sharing, self.parkings, self.drive = False, [], None
    try:
      saved = json.loads(self.path.read_text())
      self.sharing = saved["sharing"] is True
      self.parkings = [{**spot(p), "id": str(uuid.UUID(p["id"])), "fix_age_s": float(p["fix_age_s"]), "parked_at": float(p["parked_at"])} for p in saved["parkings"]][-MAX_PARKINGS:]
      self.drive = {**spot(saved["drive"]), "at": float(saved["drive"]["at"])} if saved["drive"] else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
      pass

  def save(self):
    temporary = self.path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as f:
      json.dump({"sharing": self.sharing, "parkings": self.parkings, "drive": self.drive}, f)
    os.replace(temporary, self.path)


class ParkingRecorder:
  """One entry for each time the car is switched off, with the last position of the drive."""
  def __init__(self, memory):
    self.memory = memory
    self.fix, self.seen, self.saved, self.driving = None, 0., 0., memory.drive is not None

  def update(self, onroad, parked, position, now, wall):
    """position: the newest fix or None. now: monotonic, wall: clock time."""
    m = self.memory
    if not m.sharing:
      self.driving, self.fix = False, None
      if m.parkings or m.drive:
        m.parkings, m.drive = [], None
        m.save()
      return
    if onroad:
      if not self.driving:
        self.driving, self.fix, m.drive = True, None, None
      if position is not None and position != self.fix:
        self.fix, self.seen = position, now
        if now - self.saved >= SAVE_DRIVE or m.drive is None:
          self.saved, m.drive = now, {**position, "at": wall}
          m.save()
    elif parked and self.driving:
      self.driving = False
      if self.fix is not None:
        found, age = self.fix, now - self.seen
      elif m.drive is not None:  # the power went off before the end was seen
        found, age = {k: m.drive[k] for k in ("latitude", "longitude", "bearing")}, max(0., wall - m.drive["at"])
        wall = m.drive["at"]
      else:
        found = None
      m.drive = None
      if found is not None:
        m.parkings = [*m.parkings, {**found, "id": str(uuid.uuid4()), "fix_age_s": round(min(age, 1e6)), "parked_at": round(wall)}][-MAX_PARKINGS:]
      m.save()


class Portal:
  def __init__(self, directory, page, onroad, parked, editable, position):
    self.page, self.onroad, self.parked, self.editable, self.position = page, onroad, parked, editable, position
    self.memory = Memory(Path(directory) / "portal.json")
    self.recorder = ParkingRecorder(self.memory)
    self.receipts, self.handled = [], deque(maxlen=64)
    self.wants_navigation = False
    self.catalog = self.values = None
    self.known = {"catalog": None, "values": None}  # hashes the server has
    self.read_at = None

  def read_settings(self, now, force=False):
    if not force and self.read_at is not None and now - self.read_at < SETTINGS_AGE:
      return
    self.read_at = now
    try:
      if self.catalog is None or force or int(now / 600) != getattr(self, "catalog_turn", None):
        self.catalog, self.catalog_turn = make_catalog(self.page.settings()), int(now / 600)
      self.values = {k: v for k, v in self.page.values(list(self.catalog["items"])).items() if k in self.catalog["items"] and type(v) in (bool, int, float, str)}
    except Exception as exc:  # noqa: BLE001 - the local page is starting or an older one, everything else goes on
      log.info("Settings unavailable (%s)", type(exc).__name__)

  def report(self, now, wall):
    onroad, parked = bool(self.onroad()), bool(self.parked())
    here = self.position() if self.memory.sharing else None
    self.recorder.update(onroad, parked, here, now, wall)
    self.read_settings(now)
    navigation = None
    if self.wants_navigation:
      try:
        value = self.page.destination()
        state = value.get("route_state")
        goal = value.get("destination")
        navigation = {"destination": place({**goal, "place_name": str(goal.get("place_name", ""))[:200]}) if goal else None, "state": state if state in ROUTE_STATES else "idle"}
      except Exception as exc:  # noqa: BLE001
        log.info("Navigation unavailable (%s)", type(exc).__name__)
    have = {"catalog": digest(self.catalog) if self.catalog else None, "values": digest(self.values) if self.values else None}
    return {"version": 1, "parked": parked, "editable": bool(parked and self.editable()), "parkings": self.memory.parkings,
            "position": here if self.wants_navigation and onroad else None, "navigation": navigation, "have": have,
            "catalog": self.catalog if have["catalog"] and have["catalog"] != self.known["catalog"] else None,
            "values": self.values if have["values"] and have["values"] != self.known["values"] else None, "receipts": self.receipts}

  def answer(self, reply, sent, started):
    """started: monotonic time just before the question, so that a slow answer only shortens what is left."""
    exact(reply, ("server_time", "wants", "known", "command", "acknowledged", "parkings"))
    exact(reply["wants"], ("place", "navigation"))
    self.wants_navigation = reply["wants"]["navigation"] is True
    self.known = exact(reply["known"], ("catalog", "values"))
    self.receipts = [r for r in self.receipts if r["id"] not in reply["acknowledged"]]
    kept = [p for p in self.memory.parkings if p["id"] not in reply["parkings"]]
    sharing = reply["wants"]["place"] is True
    if len(kept) != len(self.memory.parkings) or sharing != self.memory.sharing:
      self.memory.parkings, self.memory.sharing = kept, sharing
      self.memory.save()
    if reply["command"] is not None:
      command = validate_command(reply["command"], reply["server_time"])
      if command["id"] not in self.handled:
        self.handled.append(command["id"])
        reason = self.do(command, started + command["remaining"])
        self.receipts = [*self.receipts, {"id": command["id"], "status": "applied" if reason == "applied" else "rejected", "reason": reason}][-32:]
        return True
    return False

  def do(self, command, deadline):
    data = command["data"]
    try:
      if time.monotonic() >= deadline:
        return "expired"
      if command["kind"] == "navigate":
        self.page.go(data)
      elif command["kind"] == "stop":
        self.page.stop()
      else:
        return self.set(data, deadline)
      return "applied"
    except Exception as exc:  # noqa: BLE001
      log.warning("Portal command failed (%s)", type(exc).__name__)
      return "failed"

  def set(self, data, deadline):
    name = data["name"]
    item = (self.catalog or {"items": {}})["items"].get(name)
    if item is None:
      return "unknown_setting"
    try:
      value = setting_value(item, data["value"])
    except (ValueError, TypeError):
      return "invalid_value"
    if self.page.values([name]).get(name) != data["expected"]:
      self.read_settings(time.monotonic(), force=True)
      return "conflict"
    # Looked at again at the last moment: somebody may have just got in.
    if not self.parked():
      return "not_parked"
    if not self.editable():
      return "local_disabled"
    if time.monotonic() >= deadline:
      return "expired"
    self.page.set(name, value)
    self.read_settings(time.monotonic(), force=True)
    return "applied" if (self.values or {}).get(name) == value else "failed"


def last_position():
  from openpilot.common.params import Params
  try:
    value = Params("/dev/shm/params").get("LastGPSPosition")
    value = value if isinstance(value, dict) else json.loads(value)
    return spot(value)
  except (ValueError, TypeError):
    return None


def run(directory, stop):
  import requests
  from openpilot.common.params import Params
  from openpilot.sunnypilot.formosalink.cameras import ParkedOnly
  from openpilot.sunnypilot.formosalink.identity import read
  from openpilot.sunnypilot.formosalink.protocol import sign
  from openpilot.sunnypilot.formosalink.service_policy import self_hosted_origin
  params = Params()
  with requests.Session() as cloud, requests.Session() as local:
    local.trust_env = False
    portal = Portal(directory, LocalPage(local), lambda: params.get_bool("IsOnroad"), ParkedOnly(), lambda: params.get_bool("FormosaLinkRemoteWeb"), last_position)
    while not stop.is_set():
      again = False
      try:
        started = time.monotonic()
        report = portal.report(started, time.time())  # noqa: TID251 - shown to the owner as a date
        identity, private, _ = read(directory)
        started = time.monotonic()
        response = cloud.post(self_hosted_origin(identity["origin"]) + "/api/v1/agent/portal", json=sign(private, identity["device_id"], PURPOSE, report), timeout=8)
        if response.status_code == 404:  # an older server
          stop.wait(300)
          continue
        response.raise_for_status()
        if len(response.content) > MAX_PORTAL_BYTES:
          raise ValueError("oversized answer")
        again = portal.answer(response.json(), report, started)
      except Exception as exc:  # noqa: BLE001
        log.info("Portal unavailable (%s)", type(exc).__name__)
      stop.wait(.5 if again else DRIVING if params.get_bool("IsOnroad") else PARKED)


def start(directory, stop):
  thread = threading.Thread(target=run, args=(directory, stop), name="formosalink-portal", daemon=True)
  thread.start()
  return thread
