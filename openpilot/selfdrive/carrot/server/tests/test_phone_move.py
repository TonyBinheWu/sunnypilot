"""A held button really lets the car creep forward: the page's server and the control together, with a simple car in its own thread."""
import asyncio
import threading
import time
from types import SimpleNamespace as NS

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from opendbc.car.hyundai.values import HyundaiFlags
from openpilot.selfdrive.carrot.server.features import remote_move as api
from openpilot.selfdrive.controls.lib import phone_creep as pc
from openpilot.selfdrive.carrot.server.tests.test_remote_move import Car, Turn


class Drive(threading.Thread):
  """controlsd and the car, on their own like in the device"""
  def __init__(self, root):
    super().__init__(daemon=True)
    cp = NS(carFingerprint="KIA_EV6", flags=int(HyundaiFlags.CANFD), openpilotLongitudinalControl=True, passive=False, dashcamOnly=False)
    self.creep, self.over = pc.PhoneCreep(cp, NS(get_bool=lambda _: True), root), False
    self.cs = NS(canValid=True, canTimeout=False, vEgo=0., aEgo=0., standstill=True, brakePressed=True, gasPressed=False, gearShifter="drive", doorOpen=False,
                 seatbeltUnlatched=False, parkingBrake=False, brakeHoldActive=False, stockAeb=False, stockFcw=False)
    self.lead, self.enabled, self.x, self.v, self.a, self.fastest = NS(status=False, dRel=0.), False, 0., 0., 0., 0.

  def run(self):
    last = time.monotonic()
    while not self.over:
      time.sleep(.01)
      now = time.monotonic()
      dt, last = now - last, now
      self.cs.vEgo, self.cs.aEgo, self.cs.standstill = self.v, self.a if self.v else 0., self.v < .02
      command = self.creep.update(self.cs, self.enabled, self.enabled and not self.cs.brakePressed, self.lead)
      wanted = -3. if self.cs.brakePressed else command[0] if command else 2. if self.enabled else 0.  # without the phone it would drive off
      self.a += (wanted - self.a) * min(1., dt / .25)
      self.v = max(0., self.v + self.a * dt)
      self.x += self.v * dt
      self.fastest = max(self.fastest, self.v)


class Phone:
  """Answers every status like the page, after a delay there and back"""
  def __init__(self, ws, delay=0.):
    self.ws, self.delay, self.holding, self.press, self.seq, self.seen, self.mute = ws, delay, False, 0, 0, None, False
    self.task = asyncio.create_task(self.talk())

  async def talk(self):
    async for frame in self.ws:
      value = frame.json()
      asyncio.get_running_loop().call_later(self.delay, self.answer, value)

  def send(self, value):
    if not self.mute and not self.ws.closed:
      asyncio.ensure_future(self.ws.send_json(value))

  def answer(self, value):
    self.seen = value
    if value["token"]:
      self.seq += 1
      self.send({"type": "hold", "press": self.press, "seq": self.seq, "tick": value["tick"], "way": "forward"} if self.holding else {"type": "here", "tick": value["tick"]})

  def hold(self):
    self.press, self.holding = self.press + 1, True

  def release(self):
    self.holding = False
    self.send({"type": "release", "press": self.press})


@pytest.fixture
def run(tmp_path, monkeypatch):
  monkeypatch.setattr(api, "Turn", Turn)
  monkeypatch.setattr(Turn, "taken", False)
  switched = NS(on=True)
  monkeypatch.setattr(api, "may_creep", lambda params: switched.on)

  async def refusal(request):
    return None
  monkeypatch.setattr(api, "refusal", refusal)

  def start(job, delay=0.):
    async def go():
      app, car, drive = web.Application(), Car(), Drive(tmp_path / "link")
      car.zones = None  # like in D
      move = app[api.LOCAL] = api.LocalMove(tmp_path, car, link=pc.PhoneLink(tmp_path / "link"))
      move.pins.set("204815")
      app.router.add_get("/api/move/ws", api.connect)
      async with TestClient(TestServer(app)) as client:
        async def dial():
          ws = await client.ws_connect("/api/move/ws", headers={"Origin": str(client.make_url("/")).rstrip("/")})
          phone = Phone(ws, delay)
          await asyncio.sleep(.1 + delay)
          await ws.send_json({"type": "pin", "pin": "204815"})
          await asyncio.sleep(.4 + 2 * delay)
          return phone
        drive.start()
        try:
          await asyncio.wait_for(job(NS(phone=await dial(), dial=dial, move=move, car=car, drive=drive, switched=switched, link=tmp_path / "link")), 40)
        finally:
          drive.over = True
          drive.join()
    asyncio.run(go())
  return start


async def engage(t):
  t.car.still, t.drive.enabled = False, True  # NativeCar.still() is false with the cruise on
  await asyncio.sleep(.3)
  t.drive.cs.brakePressed = False
  await asyncio.sleep(.3)


async def go(t, seconds=3):
  await engage(t)
  t.phone.hold()
  await asyncio.sleep(seconds)
  assert t.drive.v > .3 and t.phone.seen["state"] == "moving" and t.phone.seen["creep"]["moving"]


async def stands(t, within, meters):
  before = t.drive.x
  await asyncio.sleep(within)
  assert t.drive.v == 0 and t.drive.x - before < meters
  still = t.drive.x
  await asyncio.sleep(.8)
  assert t.drive.x == still


@pytest.mark.parametrize("delay", [0., .1])
def test_forward_while_held_and_it_stops_when_let_go(run, delay):
  async def job(t):
    assert t.phone.seen["creep"] == {"session": False, "moving": False, "speed": 0., "reason": "need_engage"} and t.phone.seen["blocked"]["forward"]
    await go(t, 4)
    assert t.drive.fastest < 2.3 / 3.6 and t.phone.seen["moved"] == pytest.approx(t.drive.x, abs=.3) and t.phone.seen["zones"] is None
    t.phone.release()
    await stands(t, 1.3, .5)
    assert t.phone.seen["creep"]["reason"] == "released" and t.phone.seen["creep"]["session"]
    before = t.drive.x
    t.phone.hold()
    await asyncio.sleep(3)
    assert t.drive.x > before + .2
  run(job, delay)


def test_a_phone_that_says_nothing_any_more(run):
  async def job(t):
    await go(t)
    t.phone.mute = True
    await stands(t, 1.5, .7)
    t.phone.mute = False  # the same press does not go on
    await stands(t, .5, .01)
  run(job)


def test_a_closed_connection(run):
  async def job(t):
    await go(t)
    await t.phone.ws.close()
    await stands(t, 1.5, .7)
    assert t.move.phone is None and '"hold": false' in (t.link / "request.json").read_text() and t.drive.enabled  # held by the cruise until the driver ends it
  run(job)


def test_a_server_that_hangs(run):
  async def job(t):
    await go(t)
    before = t.drive.x
    time.sleep(1.5)  # the whole event loop, with the button held
    assert t.drive.v == 0 and t.drive.x - before < .7
    await asyncio.sleep(1)
    assert t.drive.v == 0 and t.phone.seen["state"] == "stopped"  # takes a new press
  run(job)


def test_a_connection_that_is_too_slow_never_moves_the_car(run):
  async def job(t):
    await engage(t)
    t.phone.hold()
    await asyncio.sleep(3)
    assert t.drive.x < .02
  run(job, .4)


@pytest.mark.parametrize("how", ["silent", "closed"])
def test_a_connection_lost_right_before_the_cruise_does_not_let_the_car_drive_off(run, how):
  async def job(t):
    t.phone.mute = True
    if how == "closed":
      await t.phone.ws.close()
    await asyncio.sleep(1)
    await engage(t)
    await stands(t, 2, .01)
  run(job)


@pytest.mark.parametrize("idle", [True, False])
def test_locked_by_driving_or_by_time_the_next_cruise_is_ordinary(run, monkeypatch, idle):
  monkeypatch.setattr(api, "AWAY", .3)

  async def job(t):
    assert (t.link / "request.json").exists()
    if idle:
      t.move.rehearsal.used -= 400
    else:
      t.car.still = False
    await asyncio.sleep(1)
    assert not (t.link / "request.json").exists() and not t.move.rehearsal.active and (idle or t.phone.ws.close_code == api.DROVE)
    t.drive.enabled, t.drive.cs.brakePressed = True, False
    await asyncio.sleep(.5)
    assert not t.drive.creep.session and t.drive.v > .2
  run(job)


def test_a_second_phone_stops_the_first(run):
  async def job(t):
    await go(t)
    await t.dial()
    await stands(t, 1.2, .7)
  run(job)


@pytest.mark.parametrize("name,value,reason", [("brakePressed", True, "brake"), ("doorOpen", True, "door"), ("seatbeltUnlatched", True, "belt"), ("gearShifter", "reverse", "gear")])
def test_what_the_driver_does_goes_first(run, name, value, reason):
  async def job(t):
    await go(t)
    setattr(t.drive.cs, name, value)
    await asyncio.sleep(.4)
    assert t.phone.seen["state"] == "stopped" and t.phone.seen["creep"]["reason"] == reason
    await stands(t, 1, .4)
  run(job)


def test_something_close_ahead_by_radar_or_sensor(run):
  async def job(t):
    await go(t)
    t.drive.lead = NS(status=True, dRel=2.)
    await stands(t, 1.2, .4)
    assert t.phone.seen["creep"]["reason"] == "close" and t.phone.seen["near"] == []
    t.drive.lead = NS(status=False, dRel=0.)
    t.phone.release()
    await asyncio.sleep(.2)
    t.phone.hold()
    await asyncio.sleep(2)
    assert t.drive.v > .2
    t.car.zones = [0, 3, 0, 0, 0, 0]  # if they are on they count
    await stands(t, 1.3, .5)
    assert t.phone.seen["near"] == [1]
  run(job)


def test_back_and_a_cruise_from_before_the_phone_do_nothing(run):
  async def job(t):
    assert t.phone.seen["blocked"]["back"] == "unsupported"
    await engage(t)
    for i in range(10):
      await t.phone.ws.send_json({"type": "hold", "press": 1, "seq": i, "tick": t.phone.seen["tick"], "way": "back"})
      await asyncio.sleep(.05)
    assert t.drive.x == 0 and t.move.rehearsal.press is None
    await t.phone.ws.send_json({"type": "lock"})  # without the PIN there is no going on either
    await asyncio.sleep(.2)
    t.phone.hold()
    await stands(t, 1, .01)
  run(job)


def test_switched_off_it_stays_a_rehearsal(run):
  async def job(t):
    await t.phone.ws.close()
    t.switched.on, t.car.still, t.car.zones = False, True, [0] * 6
    left = (t.link / "request.json").read_text()
    phone = await t.dial()
    phone.hold()
    await asyncio.sleep(1)
    assert phone.seen["state"] == "moving" and "creep" not in phone.seen and (t.link / "request.json").read_text() == left and t.drive.x == 0
  run(job)


def test_the_switch(monkeypatch):
  stored = {}
  params = NS(put_bool=stored.__setitem__)
  answers = NS(car=False, refused=None)

  async def refusal(request):
    return answers.refused
  monkeypatch.setattr(api, "refusal", refusal)
  monkeypatch.setattr(api, "may_creep", lambda params: answers.car)

  async def job():
    app = web.Application()
    app["params"] = params
    app.router.add_post("/api/move/creep", api.switch)
    async with TestClient(TestServer(app)) as client:
      own = {"Origin": str(client.make_url("/")).rstrip("/")}

      async def post(body, **headers):
        return (await client.post("/api/move/creep", json=body, headers=own | headers)).status
      assert await post({"on": 1}) == 400 and await post({}) == 400 and await post({"on": True}, Origin="http://evil.example") == 403
      answers.refused = "network"  # also over the website
      assert await post({"on": True}) == 403
      answers.refused, answers.car = None, None
      assert await post({"on": True}) == 409 and not stored
      answers.car = False
      assert await post({"on": True}) == 200 and stored == {"PhoneCreep": True, "PhoneParkMove": True}
      assert await post({"on": False}) == 200 and stored == {"PhoneCreep": False, "PhoneParkMove": False}
  asyncio.run(job())


def test_only_the_cars_that_can():
  from openpilot.cereal import car
  def params(**kind):
    cp = car.CarParams.new_message(**{"carFingerprint": "KIA_EV6", "flags": int(HyundaiFlags.CANFD), "openpilotLongitudinalControl": True} | kind)
    return NS(get=lambda _: cp.to_bytes(), get_bool=lambda _: True)
  assert api.may_creep(params()) is True and api.may_creep(None) is None
  assert api.may_creep(params(carFingerprint="HYUNDAI_IONIQ_5")) is None and api.may_creep(params(openpilotLongitudinalControl=False)) is None


class Park(threading.Thread):
  """card.py, the Panda and an EV6 in P that agrees, on their own like in the device"""
  def __init__(self, root):
    super().__init__(daemon=True)
    from openpilot.selfdrive.car.tests.test_park_move import Bench
    self.bench, self.over = Bench(root), False
    self.bench.t, self.bench.phone = time.monotonic(), False  # the real server tells it

  def run(self):
    while not self.over:
      self.bench.t = time.monotonic() - .02
      self.bench.tick()
      time.sleep(.02)


@pytest.fixture
def parked(run, tmp_path):
  def start(job):
    async def with_park(t):
      from openpilot.selfdrive.car.park_move import ParkLink
      park = Park(tmp_path / "park")
      t.move.park, t.park, t.car.still, t.drive.cs.gearShifter = ParkLink(tmp_path / "park"), park.bench, True, "park"
      await t.phone.ws.close()
      t.move.rehearsal = api.Creep(t.move.pins, t.move.link, t.move.park)
      t.phone = await t.dial()
      park.start()
      await asyncio.sleep(.5)
      try:
        await job(t)
      finally:
        park.over = True
        park.join()
    run(with_park)
  return start


def press(t, way):
  """The phone of these tests only knows forward"""
  answer = t.phone.send
  t.phone.send = lambda value: answer(value | {"way": way} if value["type"] == "hold" else value)
  t.phone.hold()


@pytest.mark.parametrize("way,gear", [("forward", "drive"), ("back", "reverse")])
def test_from_p_forward_and_back_without_a_cruise(parked, way, gear):
  async def job(t):
    creep = t.phone.seen["creep"]
    assert creep["park"] and creep["ready"] and not creep["session"] and t.phone.seen["blocked"] == {"forward": None, "back": None}
    t.car.zones = [0] * 6
    press(t, way)
    await asyncio.sleep(5)
    assert t.park.car.speed > .5 and t.phone.seen["state"] == "moving" and t.phone.seen["creep"]["gear"] == gear and t.phone.seen["moved"] > .2
    t.phone.release()
    await asyncio.sleep(1.8)
    assert t.park.car.speed == 0 and t.phone.seen["creep"]["reason"] == "released" and t.drive.x == 0
    t.phone.mute = True
    await asyncio.sleep(6)
    assert t.park.car.gear == 0 and t.park.move.phase is None
  parked(job)


@pytest.mark.parametrize("zones,reason", [(None, "sensors"), ([0, 0, 0, 0, 3, 0], "close")])
def test_back_needs_the_sensors_and_a_free_way(parked, zones, reason):
  async def job(t):
    t.car.zones = [0] * 6
    press(t, "back")
    await asyncio.sleep(4)
    assert t.park.car.speed > .3
    t.car.zones = zones
    await asyncio.sleep(2)
    assert t.park.car.speed == 0 and t.phone.seen["creep"]["reason"] == reason
  parked(job)


def test_a_cruise_engaged_out_of_habit_belongs_to_the_phone_and_back_is_off(parked):
  async def job(t):
    t.drive.cs.gearShifter, t.park.car.gear = "drive", 5
    t.park.sm["selfdriveState"].enabled = True
    await engage(t)
    await stands(t, 1, .01)  # it does not drive off
    assert t.phone.seen["creep"].get("park") is None and t.phone.seen["blocked"]["back"] == "unsupported"
    t.phone.hold()
    await asyncio.sleep(3)
    assert t.drive.v > .2 and t.park.move.phase is None
  parked(job)


def test_it_tells_when_going_back_waits_for_the_next_start():
  from opendbc.car.hyundai.values import HyundaiSafetyFlags
  from openpilot.cereal import car
  def params(flag, on):
    cp = car.CarParams.new_message(carFingerprint="KIA_EV6")
    cp.init("safetyConfigs", 1)
    cp.safetyConfigs[0].safetyParam = int(HyundaiSafetyFlags.CANFD_PARK_STEER) if flag else 0
    return NS(get=lambda _: cp.to_bytes(), get_bool=lambda _: on)
  assert [api.waits_for_start(params(*v)) for v in ((False, True), (True, True), (False, False))] == [True, False, False] and not api.waits_for_start(None)


def test_a_late_answer_from_p_does_not_talk_about_the_cruise(parked):
  async def job(t):
    assert t.phone.seen["creep"]["park"]
    (t.move.park.root / "state.json").unlink()
    t.park.move.told_at = float("inf")
    await asyncio.sleep(.5)
    creep = t.phone.seen["creep"]
    assert creep["park"] and not creep["ready"] and creep["reason"] == "slow" and t.phone.seen["blocked"]["back"] == "driving"
  parked(job)
