"""Remote cameras only while parked, and the drive status the owner sees from afar."""
from itertools import product
import json
import threading
import time
from types import SimpleNamespace

import pytest

from openpilot.sunnypilot.formosalink import cameras
from openpilot.sunnypilot.formosalink.device_health import drive_status


class State(dict):
  def update(self, timeout):
    pass


def state(age=0, **services):
  sm = State(services)
  sm.seen = sm.valid = dict.fromkeys(services, True)
  sm.logMonoTime = dict.fromkeys(services, int((time.monotonic() - age) * 1e9))
  return sm


def test_viewing_needs_every_sign_of_a_parked_car():
  guard = cameras.ParkedOnly.__new__(cameras.ParkedOnly)
  for enabled, offroad, started, line, can in product((False, True), repeat=5):
    guard.params = SimpleNamespace(get_bool=lambda key, e=enabled, o=offroad: {"FormosaLinkEnabled": e, "IsOffroad": o}[key])
    guard.sm = state(deviceState=SimpleNamespace(started=started), pandaStates=[SimpleNamespace(ignitionLine=line, ignitionCan=can)])
    assert guard() is (enabled and offroad and not (started or line or can))
  guard.params = SimpleNamespace(get_bool=lambda key: True)
  guard.sm = state(age=10, deviceState=SimpleNamespace(started=False), pandaStates=[])
  assert guard() is False


@pytest.mark.parametrize('parked', [True, False])
def test_device_refuses_a_request_of_the_server_while_driving(monkeypatch, tmp_path, parked):
  stop, leases, started = threading.Event(), [], []

  class Session:
    def __enter__(self):
      return self

    def __exit__(self, *args):
      pass

    def post(self, *args, **kwargs):
      body = {"cameras": ["driver"], "seconds": 15}
      return SimpleNamespace(raise_for_status=lambda: None, content=json.dumps(body).encode(), json=lambda: body)

  monkeypatch.setattr('requests.Session', Session)
  monkeypatch.setattr(cameras, 'read', lambda directory: ({"origin": "https://x.test", "device_id": "d"}, None, None))
  monkeypatch.setattr(cameras, 'sign', lambda *args: {})

  def lease(wanted, seconds=15):
    leases.append(wanted)
    stop.set()
  monkeypatch.setattr(cameras, 'save_lease', lease)
  monkeypatch.setattr(cameras, 'stream_camera', lambda *args: started.append(args[2]))
  # One pass: the stop event ends the loop after the lease was written.
  cameras.run(tmp_path, stop, parked=lambda: parked)
  assert leases[0] == (["driver"] if parked else [])
  assert not started


def drive(**values):
  v = {"started": True, "standstill": False, "speed": 12, "enabled": True, "lat": True, "long": True, **values}
  return state(deviceState=SimpleNamespace(started=v["started"]), carState=SimpleNamespace(standstill=v["standstill"], vEgo=v["speed"]),
               selfdriveState=SimpleNamespace(enabled=v["enabled"]), carControl=SimpleNamespace(latActive=v["lat"], longActive=v["long"]),
               peripheralState=SimpleNamespace(voltage=12480))


def test_drive_status_tells_the_assist_modes_apart():
  assert drive_status(drive(), False) == {"drive_state": "driving", "assist_state": "full", "device_input_v": 12.5}
  assert drive_status(drive(standstill=True, speed=0), False)["drive_state"] == "stopped"
  assert drive_status(drive(enabled=False, long=False), False)["assist_state"] == "steering"
  assert drive_status(drive(lat=False), False)["assist_state"] == "cruise"
  assert drive_status(drive(enabled=False, lat=False, long=False), False)["assist_state"] == "off"
  assert drive_status(drive(started=False), True)["drive_state"] == "parked"


def test_unknown_is_never_shown_as_parked_or_off():
  sm = drive()
  sm.logMonoTime = dict.fromkeys(sm, int((time.monotonic() - 30) * 1e9))
  assert drive_status(sm, True) == {"drive_state": None, "assist_state": None, "device_input_v": None}
  assert drive_status(drive(started=False), False)["drive_state"] is None
