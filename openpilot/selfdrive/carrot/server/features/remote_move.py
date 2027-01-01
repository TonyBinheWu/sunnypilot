"""Moving the car by phone on the settings page of this device, without internet.

The phone talks to this device directly, in the same network or in the hotspot of the device. What counts as held, what stops and the PIN
are those of the website, see sunnypilot/formosalink/remote_move.py. As there it is a rehearsal: the car does not move.

Only with PhoneCreep on, in an EV6, a held button really moves the car, with the driver in the seat: from P forward and back by car/park_move.py, or
forward within a cruise that the driver engaged by controls/lib/phone_creep.py. This process decides nothing about the pedals then. It only tells
them that the button is held and when the phone said so. They stop the car by themselves as soon as this gets old, also when this server hangs.
"""
import asyncio
import ipaddress
import json
import math
import os
import re
import subprocess
import time
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from openpilot.selfdrive.car.park_move import PARAM as PARK_PARAM, ParkLink
from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page
from openpilot.selfdrive.controls.lib.phone_creep import PARAM, PhoneLink, available
from openpilot.sunnypilot.formosalink.remote_move import AWAY, GAP, STEP, TELL, TOO_CLOSE, ZONES, NativeCar, PinStore, Rehearsal, Turn
from openpilot.sunnypilot.formosalink.remote_move_protocol import MAX_MESSAGE, MAX_RATE, REASONS

DIRECTORY = os.environ.get("FORMOSALINK_STATE_DIR", "/data/formosalink")  # like formosalink/identity.py, which loads the cryptography
HOTSPOT = "192.168.43.1"
NEARBY = re.compile(r"(wl|ap|eth|en|usb|rndis)")  # not the tunnels: whoever comes through one is not near the car
LOOKED = 8.   # s the sensors are read after the page has asked
MOVED, DROVE, BUSY = 4012, 4013, 4014  # why the device hangs up: another phone here, the car drives, a phone on the website


def same_network(peer, local, interfaces):
  """Whether the phone is in a network this device is part of. The website reaches this server from the device itself, that does not count."""
  try:
    address = ipaddress.ip_address(peer)
  except ValueError:
    return False
  return any(NEARBY.match(name) and ip == local and peer != local and address in ipaddress.ip_network(f"{ip}/{mask}", strict=False) for name, ip, mask in interfaces)


def interfaces():
  import socket

  import psutil
  return [(name, a.address, a.netmask) for name, addresses in psutil.net_if_addrs().items() for a in addresses if a.family == socket.AF_INET and a.netmask]


def own_password():
  """Whether the hotspot has another password than the one everybody can read in the source. None if it cannot be told."""
  from openpilot.system.ui.lib.wifi_manager import DEFAULT_TETHERING_PASSWORD
  try:
    done = subprocess.run(["nmcli", "--escape", "no", "-s", "-g", "802-11-wireless-security.psk", "connection", "show", "Hotspot"],
                          check=False, capture_output=True, encoding="utf-8", errors="replace", timeout=3)
  except (OSError, subprocess.SubprocessError):
    return None
  passwords = done.stdout.split("\n")[:-1]
  return DEFAULT_TETHERING_PASSWORD not in passwords if done.returncode == 0 and any(passwords) else None


async def refusal(request):
  """Why this phone may not rehearse, None if it may."""
  local = request.transport.get_extra_info("sockname")[0] if request.transport else ""
  # A name from the internet can point to this device, so a page from there could pass as its own. An address or a .local name cannot.
  name = urlsplit("//" + request.host).hostname or ""
  if name != local and not name.endswith(".local") or not same_network(request.remote or "", local, await asyncio.to_thread(interfaces)):
    return "network"
  if local == HOTSPOT and not (own := await asyncio.to_thread(own_password)):
    return "password_unknown" if own is None else "password"
  return None


def waits_for_start(params):
  """Going back is switched on, but the car was started without it: the Panda only learns it at the start."""
  data = params.get("CarParams") if params is not None else None
  if not data or not params.get_bool(PARK_PARAM):
    return False
  from openpilot.cereal import car
  from openpilot.selfdrive.car.park_steer import available as allowed
  with car.CarParams.from_bytes(data) as cp:
    return not allowed(cp)


def may_creep(params):
  """None for a car that cannot, else whether it is switched on."""
  data = params.get("CarParams") if params is not None else None
  if not data:
    return None
  from openpilot.cereal import car
  with car.CarParams.from_bytes(data) as cp:
    return params.get_bool(PARAM) if available(cp) else None


class Creep(Rehearsal):
  """A held button moves the car. The same rules as in the rehearsal, but the car tells how far it went and why it stopped."""
  ANSWER = .6  # s the control has to begin or to answer
  BLIND = 2.   # s in R until the sensors have to tell something

  def __init__(self, pins, link, park=None):
    super().__init__(pins)
    self.link, self.park, self.control = link, park, None
    self.cruising = False      # the cruise of the phone is on, so the button belongs to that one
    self.reversing, self.now = None, 0.  # since when it is in R
    self.waits = False         # the way from P works after the next start of the car
    self.said = None           # when this device sent the newest status the phone has answered: the button was held after that
    self.number = 0            # every press has its own for the control, also after another PIN
    self.seen = False          # the car has moved with this press
    self.told, self.why = False, None

  def message(self, now, value):
    before = self.active
    super().message(now, value)
    if self.active and not before:
      self.said = now  # a cruise that is engaged from here on is the phone's, even if its first answer is late
    elif self.active and "tick" in value and (sent := self.ticks.get(value["tick"])) is not None:
      self.said = max(self.said, sent)
    self.tell()

  def _hold(self, now, value):
    before = self.press
    if now - self.ticks.get(value["tick"], -math.inf) > GAP:  # too old for a car that moves
      if self.press is None and value["press"] > self.over:
        self.over, self.reason, self.why, self.near = value["press"], "slow", "slow", []
      return
    if before is None:
      self.seen = False
    super()._hold(now, value)
    if before is None and self.press is not None:
      self.number, self.why = max(self.number + 1, int(now * 1000)), None

  def tell(self):
    """Tells the control that the phone is there and whether the button is held. If this fails the control stops the car by itself."""
    try:
      if self.said is not None:  # also after the connection was lost: a cruise engaged now must not become an ordinary one
        # Both always know that the phone is there, only one of them that the button is held
        self.link.tell(self.said, self.number, self.press is not None and self.way == "forward" and (self.cruising or self.park is None))
        if self.park is not None:
          self.park.tell(self.said, self.number, self.press is not None and not self.cruising, self.way or "forward")
        self.told = True
      elif self.told:
        self.link.clear()
        if self.park is not None:
          self.park.clear()
        self.told = False
    except OSError:
      pass

  def session(self):
    """The driver has engaged the cruise that belongs to the phone, or the parking messages have the car."""
    return self.control is not None and self.control.get("session") is True

  def parks(self):
    return self.control is not None and self.control.get("park") is True

  def blocked(self, way):
    if self.parks():
      if self.control.get("ready") is not True:
        return "driving"
      if self.zones and max(self.zones[i] for i in ZONES[way]) >= TOO_CLOSE:
        return "close"
      # They come on by themselves in R. It does not go back blindly
      return "sensors" if way == "back" and self.zones is None and self.reversing is not None and self.now - self.reversing > self.BLIND else None
    if way == "back":
      return "unsupported"
    if not self.session():
      return "driving"
    # In D the sensors are mostly off. The driver looks ahead then, the page says so.
    return "close" if self.zones and max(self.zones[i] for i in ZONES[way]) >= TOO_CLOSE else None

  def _stop(self, reason):
    self.why = reason
    super()._stop(reason if reason in REASONS and (reason != "close" or self.zones) else "driving")  # a vehicle ahead is no zone

  def _look(self, now):
    if self.press is None:
      return
    control = self.control
    if control is not None and control.get("moving") is True:
      self.seen, self.moved = True, min(100., max(0., float(control.get("moved", 0.))))
    if now - self.heard > GAP:
      self.lost += 1
      self.noticed = max(self.noticed, now - self.heard)
      self._stop("lost")
    elif control is None:
      if now - self.began > self.ANSWER:
        self._stop("no_answer")
    elif reason := self.blocked(self.way):
      self._stop(reason if control.get("session") is True and reason != "driving" else control.get("reason") or "no_answer")
    elif control.get("moving") is not True and (self.seen or now - self.began > self.ANSWER):
      self._stop(control.get("reason") or "no_answer")

  def step(self, now, zones, supported, still):
    before, self.now = self.control, now
    self.control = self.link.status(now) if self.active else None
    self.cruising = self.control is not None and self.control.get("session") is True
    if self.park is not None and self.active and not self.cruising:
      if (told := self.park.status(now)) is not None:
        self.control = told
      elif before is not None and before.get("park") is True:
        # Late for a moment. That is no reason to talk about the cruise
        self.control = {**before, "ready": False, "moving": False, "reason": "slow"}
    self.reversing = (self.reversing or now) if self.parks() and self.control.get("gear") == "reverse" else None
    changed = super().step(now, zones, supported, still)
    self.tell()
    return changed or (before or {}).get("session") != (self.control or {}).get("session")

  def gone(self, now):
    super().gone(now)
    self.tell()  # once more: not held

  def lock(self, now):
    super().lock(now)  # only this lets go of the car's cruise
    self.said = self.control = None
    self.tell()

  def more(self):
    """What the page shows in addition"""
    control = self.control or {}
    reason = self.why if self.reason is not None else None
    value = {"session": self.session(), "moving": control.get("moving") is True, "speed": control.get("speed", 0.),
             "reason": reason or control.get("reason") or (None if self.control else "no_answer")}
    if self.waits:
      value["restart"] = True
    if self.parks():
      value |= {"park": True, "ready": control.get("ready") is True, "shift": control.get("shift") is True, "phase": control.get("phase"), "gear": control.get("gear"), "missing": control.get("missing", [])}
    return value


class LocalMove:
  """One phone at a time. The sensors are only read while somebody looks."""
  def __init__(self, directory, car=None, clock=time.monotonic, link=None, park=None):
    self.pins, self.turn, self.clock = PinStore(directory), Turn(directory), clock
    self.car, self.rehearsal = car, Rehearsal(self.pins)
    self.link, self.park, self.creeps = link or PhoneLink(), park, False
    self.reading = None, True, False
    self.phone, self.asked, self.task, self.news = None, 0., None, asyncio.Event()

  async def look(self):
    """Called for every question of a page. What the car tells, as soon as it was read once."""
    self.asked = self.clock()
    if self.task is None or self.task.done():
      if self.car is None:
        self.car = NativeCar(self.pins)
      self.step()
      self.task = asyncio.create_task(self.watch())
    return self.reading

  def step(self):
    now = self.clock()
    self.car.watch(self.phone is not None or self.reading[2])
    self.reading = self.car.read()
    if self.phone is not None and self.rehearsal.step(now, *self.reading):
      self.news.set()

  async def watch(self):
    stood = checked = self.clock()
    try:
      while self.phone is not None or self.clock() - self.asked < LOOKED:
        self.step()
        now = self.clock()
        if self.reading[2] or self.phone is None or self.creeps and self.rehearsal.session():
          stood = now
        elif now - stood > AWAY:
          self.rehearsal.lock(now)  # the next cruise, at a traffic light, is an ordinary one again
          await self.hang_up(DROVE)
        if now - checked >= 1:
          checked = now
          self.rehearsal.pin_changed(now)
        await asyncio.sleep(STEP)
    finally:
      await self.hang_up(1011)  # only if the sensors could not be read any more
      self.car.watch(False)
      self.reading = None, True, False

  async def hang_up(self, code):
    if (phone := self.phone) is not None:
      self.phone = None
      self.rehearsal.gone(self.clock())
      self.turn.release()
      asyncio.ensure_future(phone.close(code=code))  # the decision does not wait for a phone that is gone

  async def serve(self, ws, creeps=False, waits=False):
    await self.hang_up(MOVED)
    if not self.turn.acquire():
      await ws.close(code=BUSY)
      return
    if creeps or creeps != self.creeps:
      self.rehearsal = Creep(self.pins, self.link, self.park) if creeps else Rehearsal(self.pins)
    self.phone, self.creeps = ws, creeps
    self.rehearsal.waits = waits
    telling = None
    try:
      await self.look()
      self.step()
      telling = asyncio.create_task(self.tell(ws))
      await self.listen(ws)
    finally:
      if telling is not None:
        telling.cancel()
        await asyncio.gather(telling, return_exceptions=True)
      if self.phone is ws:
        await self.hang_up(1000)

  async def tell(self, ws):
    try:
      while self.phone is ws:
        self.news.clear()
        value = self.rehearsal.status(self.clock(), self.car.radar())
        if self.creeps:
          value["creep"] = self.rehearsal.more()
        await asyncio.wait_for(ws.send_json(value), 2)
        try:
          await asyncio.wait_for(self.news.wait(), STEP if self.creeps else TELL)  # the phone answers each of them
        except asyncio.TimeoutError:
          pass
    finally:
      if self.phone is ws:
        await self.hang_up(1011)

  async def listen(self, ws):
    since, count = self.clock(), 0
    async for frame in ws:
      now = self.clock()
      if now - since >= 1:
        since, count = now, 0
      count += 1
      if frame.type != WSMsgType.TEXT or count > MAX_RATE or self.phone is not ws:
        return
      before = self.rehearsal.press, self.rehearsal.reason, self.rehearsal.active
      try:
        self.rehearsal.message(now, json.loads(frame.data))
      except (ValueError, RecursionError):
        return
      if before != (self.rehearsal.press, self.rehearsal.reason, self.rehearsal.active):
        self.news.set()


LOCAL = web.AppKey("remote_move", LocalMove)


async def state(request):
  """What is missing before the PIN can be entered."""
  body = {"ok": True, "refused": await refusal(request)}
  if body["refused"] is None:
    move = request.app[LOCAL]
    try:
      zones, supported, still = await move.look()
    except Exception as exc:  # noqa: BLE001 - without the messages of openpilot there is nothing to tell
      return web.json_response({"ok": False, "error": type(exc).__name__}, status=503, headers={"Cache-Control": "no-store"})
    left = move.pins.left()
    creep = may_creep(request.app.get("params"))
    body |= {"creep": creep, "back": None if creep is None else request.app["params"].get_bool(PARK_PARAM), "pin": "none" if left is None else "locked" if left else "blocked", "still": still, "sensors": "unsupported" if not supported else "on" if zones else "off"}
  return web.json_response(body, headers={"Cache-Control": "no-store"})


async def connect(request):
  origin = urlsplit(request.headers.get("Origin", ""))
  if origin.netloc != request.host or origin.scheme != request.scheme or request.headers.get("Sec-Fetch-Site") == "cross-site" or await refusal(request):
    raise web.HTTPForbidden()
  ws = web.WebSocketResponse(max_msg_size=MAX_MESSAGE, heartbeat=8, compress=False)
  await ws.prepare(request)
  await request.app[LOCAL].serve(ws, may_creep(request.app.get("params")) is True, waits_for_start(request.app.get("params")))
  return ws


async def switch(request):
  """Lets a held button move the car, or only rehearse. The control reads it at the next start of the car."""
  require_own_page(request)
  if await refusal(request):
    raise web.HTTPForbidden()
  try:
    on = (await request.json())["on"]
  except (ValueError, KeyError, TypeError):
    raise web.HTTPBadRequest() from None
  params = request.app.get("params")
  if type(on) is not bool:
    raise web.HTTPBadRequest()
  if may_creep(params) is None:
    return web.json_response({"ok": False, "error": "car"}, status=409)
  # The page asks for both with the same words. Who switched it on before there was a way back is asked again
  for name in (PARK_PARAM, PARAM):
    await asyncio.to_thread(params.put_bool, name, on)
  return web.json_response({"ok": True, "on": on})


def register(app):
  app[LOCAL] = LocalMove(DIRECTORY, park=ParkLink())
  app.router.add_get("/api/move", state)
  app.router.add_get("/api/move/ws", connect)
  app.router.add_post("/api/move/creep", switch)
