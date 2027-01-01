"""Rehearsing to move the car on the settings page: who may, what ends it, and that nothing reaches the car."""
import asyncio
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from aiohttp import WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.carrot.server.features import remote_move as api
from openpilot.sunnypilot.formosalink.remote_move_protocol import MAX_RATE, validate_status

WIFI = [("lo", "127.0.0.1", "255.0.0.0"), ("wlan0", "192.168.43.1", "255.255.255.0"), ("tun0", "10.8.0.2", "255.255.255.0"), ("usb0", "10.1.1.1", "255.255.255.0")]


class Car:
  def __init__(self):
    self.zones, self.still, self.watched = [0] * 6, True, False

  def watch(self, on):
    self.watched = on

  def read(self):
    return list(self.zones) if self.zones and self.watched else None, True, self.still

  def radar(self):
    return None


class Turn:
  """The real one needs flock. The test of two processes is below."""
  taken = False

  def __init__(self, directory=None):
    self.mine = False

  def acquire(self):
    self.mine = not Turn.taken
    return self.mine

  def release(self):
    self.mine = False


@pytest.fixture
def run(tmp_path, monkeypatch):
  monkeypatch.setattr(api, "Turn", Turn)
  monkeypatch.setattr(Turn, "taken", False)
  nobody = SimpleNamespace(value=None)

  async def refusal(request):
    return nobody.value
  monkeypatch.setattr(api, "refusal", refusal)

  def start(job):
    async def go():
      app, car = web.Application(), Car()
      move = app[api.LOCAL] = api.LocalMove(tmp_path, car)
      move.pins.set("204815")
      app.router.add_get("/api/move", api.state)
      app.router.add_get("/api/move/ws", api.connect)
      async with TestClient(TestServer(app)) as client:
        await asyncio.wait_for(job(SimpleNamespace(client=client, move=move, car=car, refused=nobody)), 20)
    asyncio.run(go())
  return start


async def dial(t, **headers):
  return await t.client.ws_connect("/api/move/ws", headers={"Origin": str(t.client.make_url("/")).rstrip("/"), **headers})


async def status(ws, until=lambda s: True):
  while True:
    value = validate_status(await ws.receive_json(timeout=3))
    if until(value):
      return value


async def unlock(t):
  ws = await dial(t)
  await ws.send_json({"type": "pin", "pin": "204815"})
  return ws, await status(ws, lambda s: s["token"])


async def hold(ws, seen, seconds, way="forward", press=1, seq=0):
  """Like the page: ten times a second with the newest status"""
  for i in range(round(seconds * 10)):
    await ws.send_json({"type": "hold", "press": press, "seq": seq + i, "tick": seen["tick"], "way": way})
    seen = await status(ws)
    await asyncio.sleep(.1)
  return seen


@pytest.mark.parametrize("peer,local,result", [
  ("192.168.43.20", "192.168.43.1", True), ("10.1.1.7", "10.1.1.1", True),
  ("192.168.44.20", "192.168.43.1", False), ("8.8.8.8", "192.168.43.1", False),
  ("127.0.0.1", "127.0.0.1", False),         # how the website reaches this server
  ("192.168.43.1", "192.168.43.1", False), ("10.8.0.9", "10.8.0.2", False), ("", "192.168.43.1", False), ("fe80::1", "192.168.43.1", False)])
def test_only_phones_in_the_same_network(peer, local, result):
  assert api.same_network(peer, local, WIFI) is result


@pytest.mark.parametrize("host,peer,own,result", [
  ("192.168.43.1:7000", "192.168.43.20", True, None), ("192.168.43.1:7000", "192.168.43.20", False, "password"), ("192.168.43.1:7000", "192.168.43.20", None, "password_unknown"),
  ("comma.local:7000", "192.168.43.20", True, None), ("evil.example:7000", "192.168.43.20", True, "network"), ("192.168.43.1:7000", "8.8.8.8", True, "network")])
def test_a_public_password_or_a_foreign_name_is_refused(monkeypatch, host, peer, own, result):
  monkeypatch.setattr(api, "interfaces", lambda: WIFI)
  monkeypatch.setattr(api, "own_password", lambda: own)
  request = SimpleNamespace(host=host, remote=peer, transport=SimpleNamespace(get_extra_info=lambda _: ("192.168.43.1", 7000)))
  assert asyncio.run(api.refusal(request)) == result


def test_other_networks_do_not_need_the_hotspot_password(monkeypatch):
  monkeypatch.setattr(api, "interfaces", lambda: [("wlan0", "192.168.0.9", "255.255.255.0")])
  monkeypatch.setattr(api, "own_password", lambda: pytest.fail("asked"))
  request = SimpleNamespace(host="192.168.0.9:7000", remote="192.168.0.20", transport=SimpleNamespace(get_extra_info=lambda _: ("192.168.0.9", 7000)))
  assert asyncio.run(api.refusal(request)) is None


@pytest.mark.parametrize("code,output,result", [(0, "swagswagcomma\n", False), (0, "my own one\n", True), (0, "my own one\nswagswagcomma\n", False), (0, "\n", None), (10, "", None)])
def test_the_password_everybody_can_read(monkeypatch, code, output, result):
  monkeypatch.setitem(__import__("sys").modules, "openpilot.system.ui.lib.wifi_manager", SimpleNamespace(DEFAULT_TETHERING_PASSWORD="swagswagcomma"))
  monkeypatch.setattr(api.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code, stdout=output))
  assert api.own_password() is result


def test_the_known_password_is_still_the_one_of_the_hotspot():
  source = (Path(api.__file__).parents[4] / "system/ui/lib/wifi_manager.py").read_text(encoding="utf-8")
  assert f'TETHERING_IP_ADDRESS = "{api.HOTSPOT}"' in source and "'id': ('s', 'Hotspot')" in source and "DEFAULT_TETHERING_PASSWORD = " in source


def test_tells_what_is_missing(run):
  async def job(t):
    async def ask():
      return await (await t.client.get("/api/move")).json()
    await ask()
    await asyncio.sleep(.15)
    assert await ask() == {"ok": True, "refused": None, "creep": None, "back": None, "pin": "locked", "still": True, "sensors": "on"}
    t.car.zones, t.car.still = None, False
    await asyncio.sleep(.15)
    assert (await ask())["sensors"] == "off" and (await ask())["still"] is False
    t.move.pins.remove()
    assert (await ask())["pin"] == "none"
    t.refused.value = "password"
    assert await ask() == {"ok": True, "refused": "password"}  # nothing about the car for somebody who may not
  run(job)


def test_refused_phones_and_foreign_pages_get_no_connection(run):
  async def job(t):
    for headers in ({"Origin": "http://evil.example"}, {"Sec-Fetch-Site": "cross-site"}):
      with pytest.raises(WSServerHandshakeError) as e:
        await dial(t, **headers)
      assert e.value.status == 403
    t.refused.value = "password"
    with pytest.raises(WSServerHandshakeError):
      await dial(t)
  run(job)


def test_holds_with_the_pin_and_stops_on_release(run):
  async def job(t):
    ws = await dial(t)
    seen = await status(ws)
    await ws.send_json({"type": "hold", "press": 1, "seq": 1, "tick": seen["tick"], "way": "forward"})
    assert (await status(ws))["state"] == "locked"
    await ws.send_json({"type": "pin", "pin": "111222"})
    assert (await status(ws, lambda s: s["tries"] == 4))["token"] is None
    await ws.send_json({"type": "pin", "pin": "204815"})
    seen = await hold(ws, await status(ws, lambda s: s["token"]), 1)
    assert seen["state"] == "moving" and .3 < seen["moved"] < .9
    await ws.send_json({"type": "release", "press": 1})
    assert (await status(ws, lambda s: s["state"] == "stopped"))["reason"] == "released"
  run(job)


def test_silence_something_close_and_lost_sensors_stop(run):
  async def job(t):
    ws, seen = await unlock(t)
    await hold(ws, seen, .3)
    assert (await status(ws, lambda s: s["state"] == "stopped"))["reason"] == "lost"
    await hold(ws, await status(ws), .3, "back", 2, 10)
    t.car.zones = [0, 0, 0, 0, 0, 3]
    seen = await status(ws, lambda s: s["state"] == "stopped")
    assert seen["reason"] == "close" and seen["near"] == [5] and seen["blocked"]["forward"] is None
    await hold(ws, seen, .3, "forward", 3, 20)
    t.car.zones = None
    assert (await status(ws, lambda s: s["state"] == "stopped"))["reason"] == "sensors"
  run(job)


def test_a_second_phone_ends_the_first_and_needs_the_pin(run):
  async def job(t):
    first, seen = await unlock(t)
    await hold(first, seen, .3)
    second = await dial(t)
    assert (await status(second))["state"] == "locked"
    assert t.move.rehearsal.press is None
    while not (await first.receive(timeout=3)).type.name.startswith("CLOS"):
      pass
    assert first.close_code == api.MOVED
    await asyncio.sleep(.2)
    assert t.move.phone is not None and t.move.turn.mine  # the first one leaving does not end the second
  run(job)


def test_not_while_a_phone_on_the_website_has_it(run):
  async def job(t):
    Turn.taken = True
    ws = await dial(t)
    await ws.receive(timeout=3)
    assert ws.close_code == api.BUSY and t.move.phone is None
  run(job)


@pytest.mark.parametrize("send", ['{"type":"go"}', "[", "[" * 3000, '{"type":"hold","press":1}'])
def test_anything_else_ends_the_connection(run, send):
  async def job(t):
    ws, _ = await unlock(t)
    await ws.send_str(send)
    while not (await ws.receive(timeout=3)).type.name.startswith("CLOS"):
      pass
    await asyncio.sleep(.05)
    assert t.move.phone is None and not t.move.turn.mine and not t.move.rehearsal.active
  run(job)


def test_a_flood_ends_the_connection(run):
  async def job(t):
    ws, _ = await unlock(t)
    for _ in range(MAX_RATE + 2):
      await ws.send_json({"type": "release", "press": 0})
    while not (await ws.receive(timeout=3)).type.name.startswith("CLOS"):
      pass
  run(job)


def test_driving_away_ends_it_and_nobody_reads_the_sensors_any_more(run, monkeypatch):
  monkeypatch.setattr(api, "AWAY", .3)
  monkeypatch.setattr(api, "LOOKED", .3)

  async def job(t):
    ws, seen = await unlock(t)
    await hold(ws, seen, .2)
    t.car.still = False
    assert (await status(ws, lambda s: s["state"] == "stopped"))["reason"] == "driving"
    while not (await ws.receive(timeout=3)).type.name.startswith("CLOS"):
      pass
    assert ws.close_code == api.DROVE
    await asyncio.sleep(.6)
    assert t.move.task.done() and not t.car.watched
  run(job)


def test_unreadable_messages_of_the_car_stop_it(run):
  async def job(t):
    ws, seen = await unlock(t)
    await hold(ws, seen, .2)

    def broken():
      raise RuntimeError
    t.car.read = broken
    while not (await ws.receive(timeout=3)).type.name.startswith("CLOS"):
      pass
    assert t.move.rehearsal.press is None and t.move.phone is None and not t.move.turn.mine
  run(job)


def test_two_processes_take_turns(tmp_path):
  pytest.importorskip("fcntl")
  from openpilot.sunnypilot.formosalink.remote_move import Turn as Real
  website, page = Real(tmp_path), Real(tmp_path)
  assert website.acquire() and website.acquire() and not page.acquire() and page.taken() and not website.taken()
  website.release()
  assert not page.taken() and page.acquire() and website.taken()


def test_the_only_way_to_the_car_is_the_link():
  source = Path(api.__file__).read_text(encoding="utf-8")
  assert not re.search(r"PubMaster|pub_sock|sendcan|new_message|\bput(_bool|_nonblocking|_int)?\(|panda|carControl|CarController", source)
  assert source.count("PhoneLink()") == 1  # the one way to the pedals, see test_phone_move.py
