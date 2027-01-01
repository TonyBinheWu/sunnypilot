"""Rehearsal of moving the car by phone: decides and tells what the car would do, and never moves it.

Nothing here publishes a message, sends CAN, opens the panda or writes a parameter. The decision (Rehearsal) knows neither the network
nor the car: it gets messages and sensor readings with the time of this device's own clock, so a direct connection can use it as it is.

A hold only counts while the phone keeps saying so. Each of its messages names the newest status it has seen. This device knows when it
sent that one, so messages that were stuck on the way are recognized as old without trusting the clock of the phone.
"""
import asyncio
from collections import deque
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
import secrets
import statistics
import threading
import time

from openpilot.sunnypilot.formosalink.remote_move_protocol import MAX_MESSAGE, MAX_OBJECTS, PIN, PURPOSE, SERVICE, validate_request, validate_status

GAP = .3         # s without a word of the phone until it counts as let go
MAX_AGE = .5     # s, older messages do not count
IDLE = 300.      # s without a hold until the PIN is asked again
TRIES = 5
SPEED = 2 / 3.6  # m/s, as fast as it would go
FARTHEST = 10.   # m in one press
TOO_CLOSE = 3    # level of the parking sensors, within about 30 cm
STEP, TELL = .05, .1  # s
STANDING = 3.    # s the car has to stand before the device connects
AWAY = 10.       # s of driving, or without power, after which it disconnects
AREA = (-8.4, 5.4, 6.)  # m behind and ahead of the front bumper and to the sides that the picture shows
ZONES = {"forward": (0, 1, 2), "back": (3, 4, 5)}
EASY = {"123456", "654321", *(str(d) * 6 for d in range(10))}
log = logging.getLogger("formosalink-move")


class PinStore:
  """The PIN as a salted hash with the wrong tries. Set only on the device itself."""
  def __init__(self, directory):
    self.path = Path(directory) / "remote_move.json"

  def _read(self):
    try:
      value = json.loads(self.path.read_text())
      return value if len(bytes.fromhex(value["salt"])) == 16 and len(bytes.fromhex(value["hash"])) == 32 and type(value["tries"]) is int else None
    except (OSError, ValueError, TypeError, KeyError):
      return None

  def _write(self, value):
    temporary = self.path.with_suffix(".tmp")
    with open(temporary, "w", opener=lambda path, flags: os.open(path, flags, 0o600)) as file:
      json.dump(value, file)
      file.flush()
      os.fsync(file.fileno())
    os.replace(temporary, self.path)

  @staticmethod
  def _hash(pin, salt):
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)

  def left(self):
    """Tries that are left, None without a PIN."""
    value = self._read()
    return None if value is None else max(0, TRIES - value["tries"])

  def version(self):
    value = self._read()
    return value and value["hash"]

  def set(self, pin):
    if not isinstance(pin, str) or not PIN.fullmatch(pin) or pin in EASY:
      raise ValueError("PIN too easy")
    salt = secrets.token_bytes(16)
    self._write({"salt": salt.hex(), "hash": self._hash(pin, salt).hex(), "tries": 0})

  def remove(self):
    self.path.unlink(missing_ok=True)

  def check(self, pin):
    value = self._read()
    if value is None or value["tries"] >= TRIES:
      return False
    # Counted before it is compared: cutting the power does not give another try.
    self._write({**value, "tries": value["tries"] + 1})
    if not hmac.compare_digest(self._hash(pin, bytes.fromhex(value["salt"])).hex(), value["hash"]):
      return False
    self._write({**value, "tries": 0})
    return True


class Turn:
  """Only one phone at a time, over the website or directly: both are their own process. The lock ends with the process that has it.
  Without a directory there is nobody to share with."""
  def __init__(self, directory=None):
    self.path, self.file = directory and Path(directory) / "remote_move.lock", None

  def acquire(self):
    if self.path and self.file is None:
      import fcntl
      file = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
      try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
      except OSError:
        os.close(file)
        return False
      self.file = file
    return True

  def release(self):
    if self.file is not None:
      os.close(self.file)
      self.file = None

  def taken(self):
    """By somebody else"""
    if self.file is not None:
      return False
    free = self.acquire()
    self.release()
    return not free


class Rehearsal:
  def __init__(self, pins):
    self.pins = pins
    self.ticks, self.tick = {}, 0
    self.token = self.version = None
    self.active = False  # the phone that is connected now has given the PIN or the token
    self.way, self.reason, self.near = None, None, []
    self.zones, self.supported, self.still = None, True, False
    self.moved, self.result = 0., None
    self._forget()

  def _forget(self):
    self.press = None     # the press that is held
    self.over = -1        # presses up to this one are finished, it takes a new one
    self.seq = -1
    self.heard = self.began = self.used = 0.
    self.delays, self.presses, self.lost, self.noticed = deque(maxlen=3000), 0, 0, 0.

  # What the phone says

  def message(self, now, value):
    validate_request(value)
    self._idle(now)
    kind = value["type"]
    if kind == "pin":
      self.lock(now)
      self.result = None
      if self.pins.check(value["pin"]):
        self._forget()
        self.token, self.version, self.used, self.reason, self.moved = secrets.token_hex(16), self.pins.version(), now, None, 0.
        self.active = True
    elif kind == "resume":
      self.active = bool(self.token and hmac.compare_digest(self.token, value["token"]))
    elif kind == "lock":
      self.lock(now)
    elif self.active and kind == "release":
      self.over = max(self.over, value["press"])
      if self.press is not None and value["press"] >= self.press:
        self._stop("released")
    elif self.active and kind == "hold":
      self._hold(now, value)

  def _hold(self, now, value):
    self._look(now)
    sent = self.ticks.get(value["tick"])
    if value["seq"] <= self.seq or sent is None:
      return
    self.seq = value["seq"]
    if value["press"] <= self.over:
      return
    self.delays.append(now - sent)
    if now - sent > MAX_AGE:
      if self.press is None:  # a hold never begins with a slow connection
        self.over, self.reason, self.near = value["press"], "slow", []
      return
    if self.press is not None and (value["press"] != self.press or value["way"] != self.way):
      self._stop("released")
      self.over = max(self.over, value["press"])
      return
    if self.press is None:
      self.press, self.way, self.began, self.moved, self.reason, self.near = value["press"], value["way"], now, 0., None, []
      self.presses += self.blocked(self.way) is None
    self.heard = self.used = now
    self._look(now)

  # What the car and the clock say

  def blocked(self, way):
    """Why the car would not go this way, None if it would."""
    if not self.still:
      return "driving"
    if not self.supported:
      return "unsupported"
    if self.zones is None:
      return "sensors"
    return "close" if max(self.zones[i] for i in ZONES[way]) >= TOO_CLOSE else None

  def _stop(self, reason):
    self.over, self.press, self.reason = max(self.over, self.press), None, reason
    self.near = [i for i in ZONES[self.way] if self.zones[i] >= TOO_CLOSE] if reason == "close" else []

  def _look(self, now):
    if self.press is None:
      return
    self.moved = min(FARTHEST, (min(now, self.heard + GAP) - self.began) * SPEED)
    if now - self.heard > GAP:
      self.lost += 1
      self.noticed = max(self.noticed, now - self.heard)
      self._stop("lost")
    elif reason := self.blocked(self.way):
      self._stop(reason)
    elif self.moved >= FARTHEST:
      self._stop("limit")

  def step(self, now, zones, supported, still):
    """Regularly, also without any message. True if something changed that the phone has to know at once."""
    before = self.press, self.reason, self.token
    self.zones, self.supported, self.still = zones, supported, still
    self._look(now)
    self._idle(now)
    return before != (self.press, self.reason, self.token)

  def _idle(self, now):
    if self.token and self.press is None and now - self.used > IDLE:
      self.lock(now)

  def gone(self, now):
    """The connection ended, or another phone took over. Whoever comes next has to show the token or the PIN."""
    self.active = False
    if self.press is not None:
      self.lost += 1
      self.noticed = max(self.noticed, now - self.heard)
      self._stop("lost")

  def pin_changed(self, now):
    if self.token and self.pins.version() != self.version:
      self.lock(now)

  def lock(self, now):
    if self.press is not None:
      self._stop("released")
    if self.token and self.presses:
      ms = sorted(round(d * 1000) for d in self.delays)
      self.result = {"presses": self.presses, "delay": round(statistics.median(ms)) if ms else None, "worst": ms[-1] if ms else None, "lost": self.lost,
                     "noticed": round(self.noticed * 1000) if self.lost else None}
    self.token = self.reason = None
    self.active, self.near = False, []

  def status(self, now, radar):
    self.tick += 1
    self.ticks[self.tick] = now
    self.ticks.pop(self.tick - 100, None)
    left = TRIES if self.active else self.pins.left()
    state = ("none" if left is None else "blocked" if not left else "locked") if not self.active else "moving" if self.press is not None else "stopped" if self.reason else "ready"
    return validate_status({
      "type": "status", "tick": self.tick, "state": state, "way": self.way if state in ("moving", "stopped") else None, "reason": self.reason if self.active else None,
      "zones": self.zones, "near": self.near, "radar": radar, "blocked": {way: self.blocked(way) for way in ZONES}, "moved": round(self.moved, 1), "tries": left or 0,
      "token": self.token if self.active else None, "delay": round(self.delays[-1] * 1000) if self.active and self.delays else None, "result": self.result})


def radar_objects(tracks):
  """[meters ahead of the front bumper, meters to the right, 1 if it moves] of what the radars see near the car, for the picture only."""
  errors = tracks.errors
  if any(getattr(errors, name) for name in ("canError", "wrongConfig", "radarFault", "radarUnavailableTemporary")):
    return None
  behind, ahead, side = AREA
  points = [*(tracks.displayPoints if tracks.hasDisplayData else tracks.points), *tracks.standing]
  near = {(round(p.dRel, 1), round(-p.yRel, 1), int(str(p.motion) in ("ahead", "oncoming", "crossing"))) for p in points
          if behind <= p.dRel <= ahead and abs(p.yRel) <= side and not (-4.5 < p.dRel < 0 and abs(p.yRel) < .9)}  # not a number is never inside
  return [list(p) for p in sorted(near, key=lambda p: (p[0] ** 2 + p[1] ** 2, p))[:MAX_OBJECTS]]


class NativeCar:
  """Reads what the device already receives from the car."""
  def __init__(self, pins):
    from openpilot.cereal import messaging
    from openpilot.common.params import Params
    from openpilot.common.quiet_messaging import quiet
    self.params, self.pins = Params(), pins
    self.sm = quiet(messaging.SubMaster, ["deviceState", "carState", "selfdriveState"])
    self.quiet, self.messaging = quiet, messaging
    self.stood_since, self.sensors, self.tracks = None, None, None

  def still(self):
    from openpilot.sunnypilot.formosalink.telemetry import source_valid
    self.sm.update(0)
    sm = self.sm
    return bool(source_valid(sm, "deviceState", 2) and sm["deviceState"].started and source_valid(sm, "carState", .5) and sm["carState"].standstill
                and abs(sm["carState"].vEgo) < .1 and not sm["carState"].cruiseState.enabled and source_valid(sm, "selfdriveState", 1) and not sm["selfdriveState"].enabled)

  def ready(self):
    """A PIN is set and the car stands with its power on."""
    if not self.params.get_bool("FormosaLinkEnabled") or self.pins.left() is None or not self.still():
      self.stood_since = None
      return False
    self.stood_since = self.stood_since or time.monotonic()
    return time.monotonic() - self.stood_since >= STANDING

  def watch(self, on):
    """The sensor messages are only read while somebody looks."""
    if not on:
      self.sensors = self.tracks = None
    elif self.tracks is None:
      from openpilot.cereal import car
      from openpilot.selfdrive.ui.parking_sensors import ParkingSensors, sensor_bus
      raw = self.params.get("CarParams")
      bus = None
      if raw:
        with car.CarParams.from_bytes(raw) as cp:
          bus = sensor_bus(cp)
      self.sensors = None if bus is None else ParkingSensors(bus)
      self.tracks = self.quiet(self.messaging.SubMaster, ["liveTracks"])

  def read(self):
    """(zones, whether this car tells them, whether it stands)"""
    still = self.still()
    return self.sensors.read(time.monotonic()) if self.sensors else None, self.sensors is not None, still

  def radar(self):
    from openpilot.sunnypilot.formosalink.telemetry import source_valid
    if self.tracks is None:
      return None
    self.tracks.update(0)
    return radar_objects(self.tracks["liveTracks"]) if source_valid(self.tracks, "liveTracks", .5) else None


async def serve(identity, private, car, rehearsal, stop, turn=None, *, clock=time.monotonic, connector=None):
  """One connection to the site. The decision goes on by itself: it does not wait for the network."""
  import aiohttp

  from openpilot.sunnypilot.formosalink.protocol import canonical, sign
  from openpilot.sunnypilot.formosalink.service_policy import self_hosted_origin
  url = self_hosted_origin(identity["origin"]).replace("https://", "wss://", 1).replace("http://", "ws://", 1)
  timeout, turn = aiohttp.ClientTimeout(total=None, connect=5, sock_read=30), turn or Turn()
  async with aiohttp.ClientSession(timeout=timeout, connector=connector, cookie_jar=aiohttp.DummyCookieJar(), trust_env=False) as session:
    async with session.ws_connect(url + "/api/v1/agent/move/ws", heartbeat=10, max_msg_size=MAX_MESSAGE) as cloud:
      await cloud.send_str(canonical(sign(private, identity["device_id"], PURPOSE, {"service": SERVICE})).decode())
      if await cloud.receive_json(timeout=5) != {"type": "ready", "service": SERVICE}:
        raise ValueError("unsupported service")
      viewer, news = None, asyncio.Event()

      async def decide():
        looked, stood = -1., clock()
        while not stop.is_set():
          now = clock()
          if viewer is not None:
            if rehearsal.step(now, *car.read()):
              news.set()
            if rehearsal.still:
              stood = now
            elif now - stood > AWAY:
              return
          if now - looked >= 1:
            looked = now
            rehearsal.pin_changed(now)
            if viewer is None and (not car.ready() or turn.taken()):
              return
          await asyncio.sleep(STEP)

      async def tell():
        while True:
          try:
            await asyncio.wait_for(news.wait(), TELL)
          except asyncio.TimeoutError:
            pass
          news.clear()
          if viewer is not None:
            await asyncio.wait_for(cloud.send_json({"id": viewer, "data": rehearsal.status(clock(), car.radar())}), 2)

      async def listen():
        nonlocal viewer
        async for frame in cloud:
          if frame.type != aiohttp.WSMsgType.TEXT:
            return
          value = json.loads(frame.data)
          if not isinstance(value, dict):
            raise ValueError("invalid frame")
          if value.get("type") == "open":
            if not turn.acquire():
              return
            rehearsal.gone(clock())
            car.watch(True)
            viewer = value["id"]
          elif value.get("type") == "close":
            if value.get("id") == viewer:
              viewer = None
              car.watch(False)
              rehearsal.gone(clock())
              turn.release()
          elif viewer is not None and value.get("id") == viewer:
            before = rehearsal.press, rehearsal.reason, rehearsal.active
            rehearsal.message(clock(), value.get("data"))
            if before != (rehearsal.press, rehearsal.reason, rehearsal.active):  # the rest waits for the next regular status
              news.set()

      tasks = [asyncio.create_task(job()) for job in (decide, tell, listen)]
      try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
          task.result()
      finally:
        for task in tasks:
          task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        car.watch(False)
        rehearsal.gone(clock())
        turn.release()


def run(directory, stop):
  from openpilot.sunnypilot.formosalink.identity import read
  pins, turn, car, rehearsal = PinStore(directory), Turn(directory), None, None
  while not stop.is_set():
    try:
      if pins.left() is not None:
        if car is None:
          car, rehearsal = NativeCar(pins), Rehearsal(pins)
        if car.ready() and not turn.taken():
          identity, private, _ = read(directory)
          asyncio.run(serve(identity, private, car, rehearsal, stop, turn))
    except Exception as exc:  # noqa: BLE001 - never the messages: they can hold the PIN
      log.info("Rehearsal unavailable (%s)", type(exc).__name__)
    stop.wait(2)


def start(directory, stop):
  thread = threading.Thread(target=run, args=(directory, stop), name="formosalink-move", daemon=True)
  thread.start()
  return thread
