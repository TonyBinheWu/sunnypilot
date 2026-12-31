import asyncio
import json
from types import SimpleNamespace

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from openpilot.selfdrive.car.nav_signal import NavSignalController, parse_phone_value
from openpilot.selfdrive.carrot.server import parked_indicator, signal_lamps as api


class Params(dict):
  put = put_bool = dict.__setitem__


def serve(run, status=None):
  async def go():
    app, params = web.Application(), Params()
    app["params"] = params
    api.register(app)
    app[api.STATE].read = lambda: status
    async with TestClient(TestServer(app)) as client:
      origin = {"Origin": str(client.make_url("")).rstrip("/")}
      async def post(path, data, headers=origin):
        response = await client.post("/api/hyundai/signals" + path, json=data, headers=headers)
        return response.status, await response.json() if response.content_type == "application/json" else None
      await run(client, post, params)
  asyncio.run(go())


def test_a_press_lights_the_lamp_until_the_page_is_gone_and_is_not_the_drivers():
  async def run(client, post, params):
    status, first = await post("/press", {"side": "left"})
    assert status == 200 and first["id"]
    car = NavSignalController()
    def step(now, **kw):
      car.phone.value = parse_phone_value(json.dumps(params["Ev6PhoneSignal"]))
      return car.update(now, **kw)[:2]
    pressed = params["Ev6PhoneSignal"]["time"]
    assert step(pressed + .1) == ("phone", "left")
    assert step(pressed + 2.9) == ("phone", "left") and step(pressed + 3.1) == (None, None)
    assert (await post("/press", {"repeat": first["id"]}))[1]["id"] == first["id"]
    assert (await post("/press", {"repeat": first["id"] - 1}))[1]["id"] == 0
    _, off = await post("/press", {"side": ""})
    assert off["id"] > first["id"] and params["Ev6PhoneSignal"]["side"] == ""
    assert (await post("/press", {"repeat": first["id"]}))[1]["id"] == 0
  serve(run, {"on": ""})


def test_without_the_indicator_output_of_the_car_nothing_is_asked():
  async def run(client, post, params):
    assert await (await client.get("/api/hyundai/signals")).json() == {"ok": True, "supported": False, "signals": None}
    assert (await post("/press", {"side": "right"}))[0] == 409 and not params
  serve(run)


@pytest.mark.parametrize("path,data", [("/press", {"side": "both"}), ("/press", {}), ("/press", []), ("/automatic", {"on": 1})])
def test_a_wrong_request_changes_nothing(path, data):
  async def run(client, post, params):
    assert (await post(path, data))[0] == 400 and not params
  serve(run, {"on": ""})


def test_another_website_cannot_signal():
  async def run(client, post, params):
    for path, data in (("/press", {"side": "left"}), ("/automatic", {"on": False})):
      assert (await post(path, data, {"Origin": "http://other"}))[0] == 403
    assert not params
    assert (await post("/automatic", {"on": False}))[0] == 200 and params == {"Ev6NavSignal": False}
  serve(run, {"on": ""})


def test_the_page_tells_what_is_missing(monkeypatch):
  monkeypatch.setattr(api, "unavailable_reason", lambda params: "send_mode_unsupported")
  async def run(client, post, params):
    assert (await (await client.get("/api/hyundai/signals?why=1")).json())["reason"] == "send_mode_unsupported"
    assert "reason" not in await (await client.get("/api/hyundai/signals")).json()
  serve(run)


@pytest.mark.parametrize("kick,mode,harness,flag,platform,started,reason", [
  (True, 1, 1, False, "KIA_EV9", 0, "send_mode_unsupported"), (True, 2, 1, True, "KIA_EV6", 0, "send_mode_unsupported"),
  (True, 1, 1, True, "KIA_EV6", 1, None), (True, 1, 1, True, "KIA_EV6", 0, "restart_required"), (True, 0, 1, True, "KIA_EV6", 1, "restart_required"),
  (True, 0, 0, False, "KIA_EV6", 0, "harness_required"), (True, 0, 1, False, "KIA_EV9", 0, "spas_not_active"),
  (True, 0, 1, True, "KIA_EV9", 0, None), (False, 1, 0, False, "KIA_EV6", 0, "spas_setting_off")])
def test_reason(kick, mode, harness, flag, platform, started, reason):
  from openpilot.cereal import car
  from opendbc.car.hyundai.values import HyundaiFlags, HyundaiSafetyFlags
  cp = car.CarParams.new_message(brand="hyundai", carFingerprint=platform)
  cp.init("safetyConfigs", 1)[0].safetyParam = int(HyundaiSafetyFlags.CANFD_SPAS_PIGGYBACK) * started
  if flag:
    cp.flags = int(HyundaiFlags.CANFD_BLINKER_KICK | HyundaiFlags.CANFD_SPAS_BLINKERS)
  ints = {"CanfdBlinkerKickMode": mode, "HyundaiCameraSCC": harness}
  params = SimpleNamespace(get=lambda _: cp.to_bytes(), get_int=ints.get, get_bool=lambda key: key == "CanfdBlinkerKick" and kick)
  assert parked_indicator.unavailable_reason(params) == reason


def test_an_old_report_does_not_count(monkeypatch):
  status = api.Status()
  status.value, status.at, status.sock = {"on": ""}, 100., object()
  import openpilot.cereal.messaging as messaging
  monkeypatch.setattr(messaging, "recv_one_or_none", lambda _: None)
  monkeypatch.setattr(api, "time", SimpleNamespace(monotonic=lambda: 100.5))
  assert status.read() == {"on": ""}
  monkeypatch.setattr(api, "time", SimpleNamespace(monotonic=lambda: 101.5))
  assert status.read() is None
