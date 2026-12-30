"""The parked guard: watches both cameras of a parked car and keeps ten seconds when something moves close by.

Off unless the owner switches it on, in the settings of the device or on the website. Works only with the ignition off, looks at pictures on the
device itself, and only the ten seconds of an event leave it. Nothing here can reach the car.
"""
import base64
from collections import deque
import json
import logging
import os
from pathlib import Path
import threading
import time
import uuid

from openpilot.sunnypilot.formosalink import cameras
from openpilot.sunnypilot.formosalink.portal_protocol import GUARD_PURPOSE, MAX_SHOT, MAX_SHOTS

KEY = "FormosaLinkSentry"
LEAVE = 60.                 # s after parking, the driver gets out
RATE = .5                   # s between two pictures of a camera
BEFORE, AFTER = 3., 7.      # s kept around the moment
PAUSE = 60.                 # s until the next event
MOST_AN_HOUR, KEPT = 12, 20
LOW, ENOUGH = 11.8, 12.3    # V at the device
BLIND = 40.                 # s without a picture
BLOCKS = {1: 16, 2: 7, 3: 3}  # of 144 that have to move
log = logging.getLogger("formosalink-guard")


class Small:
  """Every third pixel of a camera picture, as a picture of its own that the JPEG encoder takes."""
  def __init__(self, frame, step=3):
    import numpy as np
    width, height, stride = frame.width, frame.height, frame.stride
    y = np.frombuffer(frame.data, np.uint8, stride * height).reshape(height, stride)[:, :width]
    uv = np.frombuffer(frame.data, np.uint8, stride * (height // 2), getattr(frame, "uv_offset", stride * height)).reshape(height // 2, stride)[:, :width].reshape(height // 2, width // 2, 2)
    y, uv = y[::step, ::step], uv[::step, ::step]
    height, width = min(y.shape[0] // 2, uv.shape[0]) * 2, min(y.shape[1] // 2, uv.shape[1]) * 2
    self.y = y[:height, :width].copy()
    self.width, self.height, self.stride, self.uv_offset = width, height, width, width * height
    self.data = self.y.tobytes() + uv[:height // 2, :width // 2].tobytes()


class Motion:
  """Moving parts of a still camera's picture. Light that changes everywhere at once is no movement."""
  def __init__(self, level):
    self.need, self.still, self.recent = BLOCKS[level], None, deque(maxlen=4)

  def update(self, y):
    import numpy as np
    rows, columns = y.shape[0] // 9, y.shape[1] // 16
    cells = y[:rows * 9, :columns * 16].reshape(9, rows, 16, columns)
    now = np.stack([cells.mean(axis=(1, 3), dtype=np.float32), cells.std(axis=(1, 3), dtype=np.float32)])
    if self.still is None:
      self.still = now
      return False
    gain = np.array([[[self.still[0].mean() / max(1., now[0].mean())]], [[1.]]], np.float32)
    moved = np.abs(now * np.clip(gain, .5, 2.) - self.still).max(axis=0) > 7. + .04 * self.still[0]
    count = int(moved.sum())
    everywhere = count > 100
    pace = np.where(moved, .5 if everywhere else .02, .08)  # something that stays becomes part of the place
    self.still += (now - self.still) * pace
    self.recent.append(count >= self.need and not everywhere)
    return sum(self.recent) >= 3


class Guard:
  def __init__(self, directory):
    self.folder = Path(directory) / "guard"
    self.lock, self.level, self.state = threading.Lock(), 0, "off"
    self.low, self.parked_since, self.seen_at = False, None, None
    self.motion, self.shots, self.event, self.quiet_until, self.times = {}, deque(maxlen=MAX_SHOTS), None, 0., deque(maxlen=MOST_AN_HOUR)

  def status(self):
    with self.lock:
      return {"level": self.level, "state": self.state}

  def decide(self, now, level, parked, volts):
    """Whether to look now."""
    level = level if level in (0, 1, 2, 3) else 0
    if not parked:
      self.parked_since = None
    elif self.parked_since is None:
      self.parked_since = now
    if volts is not None:
      self.low = volts < (ENOUGH if self.low else LOW)
    state = "off" if not level else "driving" if not parked else "low_power" if self.low else "waiting" if now - self.parked_since < LEAVE else "armed"
    if state != "armed" or level != self.level:
      self.motion, self.event, self.seen_at = {}, None, now
      self.shots.clear()
    elif self.state not in ("armed", "no_camera"):
      self.seen_at = now  # it begins to look
    elif now - self.seen_at > BLIND:
      state = "no_camera"
    with self.lock:
      self.level, self.state = level, state
    return state in ("armed", "no_camera")

  def look(self, now, wall, camera, small):
    """Returns a finished event: (wall time, camera, [(camera, seconds, picture)]) or None."""
    self.seen_at = now
    self.shots.append((camera, now, small))
    moving = self.motion.setdefault(camera, Motion(self.level)).update(small.y)
    if self.event is None:
      full = len(self.times) == MOST_AN_HOUR and now - self.times[0] < 3600.
      if moving and now >= self.quiet_until and not full:
        self.event = now, wall, camera
      return None
    begin, at, first = self.event
    if now - begin < AFTER:
      return None
    kept = [(c, t - (begin - BEFORE), s) for c, t, s in self.shots if t >= begin - BEFORE]
    self.event, self.quiet_until = None, now + PAUSE
    self.times.append(now)
    return at, first, kept

  # ---- on disk until it is sent ----

  def keep(self, event, encode):
    at, camera, kept = event
    shots = []
    for name, seconds, small in kept:
      data = encode(small)
      if len(data) <= MAX_SHOT:
        shots.append({"camera": name, "ms": max(0, round(seconds * 1000)), "jpeg": base64.b64encode(data).decode("ascii")})
    if not shots:
      return
    self.folder.mkdir(mode=0o700, exist_ok=True)
    value = {"version": 1, "id": str(uuid.uuid4()), "at": round(at), "camera": camera, "shots": shots}
    target = self.folder / f"{round(at)}-{value['id']}.json"
    temporary = target.with_suffix(".tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as f:
      json.dump(value, f)
    os.replace(temporary, target)
    for old in sorted(self.folder.glob("*.json"))[:-KEPT]:
      old.unlink(missing_ok=True)

  def waiting(self):
    return sorted(self.folder.glob("*.json"))


def send(guard, stop, directory):
  """Uploads what is on disk, the oldest first."""
  import requests
  from openpilot.sunnypilot.formosalink.identity import read
  from openpilot.sunnypilot.formosalink.protocol import sign
  from openpilot.sunnypilot.formosalink.service_policy import self_hosted_origin
  while not stop.wait(3.):
    for path in guard.waiting():
      try:
        value = json.loads(path.read_text())
        identity, private, _ = read(directory)
        response = requests.post(self_hosted_origin(identity["origin"]) + "/api/v1/agent/guard", json=sign(private, identity["device_id"], GUARD_PURPOSE, value), timeout=30)
        if response.status_code not in (400, 403, 413):  # refused for good
          response.raise_for_status()
        path.unlink(missing_ok=True)
      except ValueError:
        path.unlink(missing_ok=True)
      except Exception as exc:  # noqa: BLE001 - no connection
        log.info("Guard event waits (%s)", type(exc).__name__)
        stop.wait(30.)
        break


def run(guard, stop):
  from openpilot.cereal import messaging
  from openpilot.common.params import Params
  from openpilot.sunnypilot.formosalink.cameras import CAMERAS, NativeCamera, ParkedOnly, encode_nv12
  params, parked, sm, sources = Params(), ParkedOnly(), messaging.SubMaster(["peripheralState"]), {}
  while not stop.is_set():
    started = time.monotonic()
    looking = False
    try:
      sm.update(0)
      volts = sm["peripheralState"].voltage / 1000 if sm.valid["peripheralState"] else None
      looking = guard.decide(started, params.get_int(KEY), parked(), volts if volts and volts > 5 else None)
      if looking:
        cameras.guarding.update(CAMERAS)
        for camera in CAMERAS:
          try:
            if camera not in sources:
              sources[camera] = NativeCamera(camera, encoder=Small)
            small, _, _ = sources[camera]()
          except Exception as exc:  # noqa: BLE001 - camerad starts, or one camera is missing
            log.info("Guard camera %s unavailable (%s)", camera, type(exc).__name__)
            continue
          event = guard.look(time.monotonic(), time.time(), camera, small)  # noqa: TID251 - shown as a date
          if event:
            guard.keep(event, encode_nv12)
    except Exception as exc:  # noqa: BLE001 - a full disk or a restarted service must not end the watch
      log.warning("Guard failed (%s)", type(exc).__name__)
    if not looking:
      cameras.guarding.clear()
      sources.clear()
    stop.wait(max(.05, RATE - (time.monotonic() - started)) if looking else 2.)
  cameras.guarding.clear()


def start(guard, stop):
  threads = [threading.Thread(target=run, args=(guard, stop), name="formosalink-guard", daemon=True),
             threading.Thread(target=send, args=(guard, stop, guard.folder.parent), name="formosalink-guard-send", daemon=True)]
  for thread in threads:
    thread.start()
  return threads
