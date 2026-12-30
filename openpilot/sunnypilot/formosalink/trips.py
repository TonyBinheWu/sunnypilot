"""One entry for each drive: how far, how much of it assisted, how often the driver took over, and the way.

Recorded only after the owner switched the trip log on. Listens only, nothing here drives the car.
"""
import json
import logging
import math
import os
from pathlib import Path
import threading
import time
import uuid

from openpilot.sunnypilot.formosalink.portal_protocol import MAX_PATH, trip

MIN_TRIP = 200.      # m, shorter moves are no trip
MAX_GAP = 2.         # s between two speeds that may be joined
STEP = 25.           # m between two points of the way
SAVE = 60.           # s, a device that loses power still knows most of the drive
WAITING = 30         # trips kept while there is no connection
PAUSE = .2           # s
log = logging.getLogger("formosalink-trips")


def metres(a, b):
  return math.hypot((a[0] - b[0]) * 111195, (a[1] - b[1]) * 111195 * math.cos(math.radians(a[0])))


def thinner(path):
  """Every second point, always with both ends."""
  return [*path[:-1:2], path[-1]]


class TripLog:
  """Used by two threads: one listens to the car, the other reports."""
  def __init__(self, path):
    self.path, self.lock = Path(path), threading.Lock()
    self.enabled, self.waiting, self.current = False, [], None
    self.previous, self.engaged, self.saved, self.step = None, False, 0., STEP
    try:
      value = json.loads(self.path.read_text())
      self.enabled = value["enabled"] is True
      self.waiting = [trip(t) for t in value["waiting"]][-WAITING:]
      self.current = self._checked(value["current"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
      pass
    if self.current:  # the power went off during the drive
      self._finish()

  @staticmethod
  def _checked(value):
    if value is not None:
      trip(value)
    return value

  def _save(self):
    temporary = self.path.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as f:
      json.dump({"enabled": self.enabled, "waiting": self.waiting, "current": self.current}, f)
    os.replace(temporary, self.path)

  def allow(self, enabled):
    with self.lock:
      if enabled != self.enabled:
        self.enabled = enabled
        if not enabled:
          self.waiting, self.current = [], None
        self._save()

  def first(self, count):
    with self.lock:
      return self.waiting[:count]

  def sent(self, identifiers):
    with self.lock:
      kept = [t for t in self.waiting if t["id"] not in identifiers]
      if len(kept) != len(self.waiting):
        self.waiting = kept
        self._save()

  def add(self, now, wall, speed, assisted, engaged, position, level=None):
    """now: monotonic. assisted: some assistance moves the car. position: (lat, lon) or None. level: percent or None."""
    with self.lock:
      if not self.enabled or not math.isfinite(speed) or wall < 1.7e9:  # the clock is not set yet
        self.previous = None
        return
      speed = abs(speed)
      if self.current is None:
        self.step, self.saved = STEP, now
        self.current = {"id": str(uuid.uuid4()), "started_at": wall, "ended_at": wall, "moving_s": 0., "driven_m": 0., "assisted_m": 0., "takeovers": 0, "max_kph": 0.,
                        "level_start": level, "level_end": level, "path": []}
      t = self.current
      if self.previous is not None and 0 < now - self.previous[0] <= MAX_GAP:
        dt = now - self.previous[0]
        way = dt * (speed + self.previous[1]) / 2
        t["driven_m"] += way
        t["assisted_m"] += way if assisted else 0.
        t["moving_s"] += dt if speed > .3 else 0.
        if self.engaged and not engaged and speed > 1.:
          t["takeovers"] += 1
      self.previous, self.engaged = (now, speed), engaged
      t["ended_at"], t["max_kph"] = max(wall, t["started_at"]), max(t["max_kph"], min(speed * 3.6, 400.))
      if level is not None:
        t["level_end"] = level
        t["level_start"] = level if t["level_start"] is None else t["level_start"]
      if position is not None and (not t["path"] or metres(position, t["path"][-1]) >= self.step):
        t["path"].append([round(position[0], 5), round(position[1], 5)])
        if len(t["path"]) > MAX_PATH - 1:
          t["path"], self.step = thinner(t["path"]), self.step * 2
      if now - self.saved >= SAVE:
        self.saved = now
        self._save()

  def _finish(self):
    if self.current["driven_m"] >= MIN_TRIP:
      self.waiting = [*self.waiting, trip(self.current)][-WAITING:]
    self.current = self.previous = None
    self.engaged = False
    self._save()

  def end(self):
    with self.lock:
      if self.current is not None:
        self._finish()


def listen(trips, stop, position, level):
  """10 Hz messages are enough for distances, and none is missed that matters for a take-over."""
  from openpilot.cereal import messaging
  sm = messaging.SubMaster(["carState", "carControl", "selfdriveState", "deviceState"])
  while not stop.is_set():
    onroad = False
    try:
      sm.update(0)
      onroad = bool(sm["deviceState"].started) and sm.valid["deviceState"]
      if sm.updated["deviceState"] and sm.valid["deviceState"] and not onroad:
        trips.end()
      if onroad and sm.updated["carState"] and sm.valid["carState"]:
        control, engaged = sm["carControl"], sm.valid["selfdriveState"] and bool(sm["selfdriveState"].enabled)
        assisted = engaged or sm.valid["carControl"] and bool(control.latActive or control.longActive)
        where = position()
        trips.add(time.monotonic(), time.time(), sm["carState"].vEgo, assisted, engaged, (where["latitude"], where["longitude"]) if where else None, level())  # noqa: TID251 - shown as a date
    except Exception as exc:  # noqa: BLE001 - a full disk must not end the thread
      log.warning("Trip log failed (%s)", type(exc).__name__)
    stop.wait(PAUSE if onroad else 1.)


def start(trips, stop, position, level):
  thread = threading.Thread(target=listen, args=(trips, stop, position, level), name="formosalink-trips", daemon=True)
  thread.start()
  return thread
