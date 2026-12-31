"""The device's part in the fleet overview: nothing without permission, nothing private, and leaving works from both sides."""
import json
import re
import struct
import threading
from pathlib import Path

import pytest

from openpilot.sunnypilot.formosalink.fleet import ALERT, EVERY, FAULTS, KEY, LEFT, NOTICE, Fleet, language
from openpilot.sunnypilot.formosalink.fleet_protocol import FAULTS as KINDS
from openpilot.sunnypilot.formosalink.fleet_protocol import CLIP, private, validate_report
from openpilot.sunnypilot.formosalink.portal import make_catalog

ROOT = Path(__file__).resolve().parents[2]


def yes(wanted=True, takeovers=False, clips=False):
  return {"wanted": wanted, "takeovers": takeovers, "clips": clips}


class Params(dict):
  def get_bool(self, key):
    return bool(self.get(key))


@pytest.fixture
def made(tmp_path):
  told, asked = [], []

  def recommended():
    asked.append(1)
    return {"ShowLaneInfo": 2, "DeviceSceneDim": True, "WifiPassword": 1, "Text": "x"}
  params = Params({KEY: True, "CarName": "KIA_EV6", "CarVin": "KNDC3DLC5N5000000", "DongleId": "abcdef0123456789"})
  return Fleet(tmp_path, params, recommended, lambda: 1_767_000_000, lambda: told.append(1)), params, told, asked


def test_asks_first_and_tells_the_owner_once(made, tmp_path):
  fleet, params, told, asked = made
  assert fleet.report(0) == {"version": 2, "allowed": True, "report": None, "takeovers": None} and not asked
  assert fleet.answer(yes(True), 100.) == 0 and told == [1]
  report = fleet.report(1)["report"]
  assert report == {"car": "KIA_EV6", "recommended": {"ShowLaneInfo": 2, "DeviceSceneDim": True}, "faults": [], "updated_at": 1_767_000_000}
  assert fleet.answer(yes(True), 100.) == EVERY and told == [1]
  again = Fleet(tmp_path, params, dict, lambda: None, lambda: told.append(2))
  again.answer(yes(True), 100.)
  assert told == [1]


def test_leaving_on_the_device_and_on_the_website(made):
  fleet, params, _, _ = made
  fleet.answer(yes(True), 100.)
  params[KEY] = False
  assert fleet.report(1) == {"version": 2, "allowed": False, "report": None, "takeovers": None} and fleet.answer(yes(False), 100.) == LEFT
  params[KEY] = True
  assert fleet.report(2)["report"] is None
  assert fleet.answer(yes(False), 100.) == EVERY and fleet.report(3)["report"] is None


def test_a_server_cannot_overrule_the_switch(made):
  fleet, params, told, _ = made
  params[KEY] = False
  assert fleet.answer(yes(True), 100.) == LEFT and fleet.report(1)["report"] is None and not told
  for reply in ({}, {"wanted": True}, {**yes(), "wanted": 1}, {**yes(), "command": "x"}, [], None):
    with pytest.raises(ValueError):
      fleet.answer(reply, 100.)


def test_faults_by_kind_without_their_details(made):
  fleet, params, _, _ = made
  fleet.answer(yes(True), 100.)
  params["Offroad_CarrotAutoUpdateFailed"] = {"text": "secret path", "extra": "/data/x"}
  assert fleet.report(1)["report"]["faults"] == ["auto_update"] and "secret" not in json.dumps(fleet.report(2))
  assert set(FAULTS.values()) == set(KINDS)


def test_the_last_recommendation_stays_while_driving(made):
  fleet, _, _, asked = made
  fleet.answer(yes(True), 100.)
  first = fleet.report(0)["report"]["recommended"]

  def refused():
    raise OSError
  fleet.recommended = refused
  assert fleet.report(1000)["report"]["recommended"] == first and len(asked) == 1


@pytest.mark.parametrize("name", ["", "MOCK", None, b"KIA_EV6", "a b", "KIA_EV6\n"])
def test_car_names(made, name):
  fleet, params, _, _ = made
  params["CarName"] = name
  assert fleet.car() == ("KIA_EV6" if name == b"KIA_EV6" else None)


def test_the_format_has_no_room_for_more():
  good = {"car": "KIA_EV6", "recommended": None, "faults": [], "updated_at": None}
  assert validate_report({"version": 1, "allowed": True, "report": good})
  for bad in ({**good, "vin": "x"}, {**good, "car": "kia ev6"}, {**good, "faults": ["other"]}, {**good, "faults": ["update"] * 2}, {**good, "updated_at": 5},
              {**good, "recommended": {"MapboxToken": 1}}, {**good, "recommended": {"X": "text"}}, {**good, "recommended": {"X": 1e99}}):
    with pytest.raises(ValueError):
      validate_report({"version": 1, "allowed": True, "report": bad})
  with pytest.raises(ValueError):
    validate_report({"version": 1, "allowed": False, "report": good})


def test_private_settings_stay_in_the_car():
  for name in ("GithubSshKeys", "WifiSsid", "CarVin", "DongleId", "HardwareSerial", "MapboxToken", "CarrotExceptionDiscordWebhookUrl", "LastGPSPosition", "NavDestination", "ApiKey"):
    assert private(name), name
  rows = json.loads((ROOT / "openpilot/selfdrive/carrot_settings.json").read_text(encoding="utf-8"))["params"]
  assert not [p["name"] for p in rows if private(p["name"])]
  catalog = make_catalog({"items_by_group": {"a": [{"name": "MapboxToken", "default": ""}, {"name": "ShowLaneInfo", "default": 1}]}})
  assert set(catalog["items"]) == {"ShowLaneInfo"}


def test_the_switch_and_the_notice_exist_on_the_device():
  keys = (ROOT / "openpilot/common/params_keys.h").read_text(encoding="utf-8")
  assert '{"FormosaLinkFleet", {PERSISTENT, BOOL, "1"}}' in keys and f'"{ALERT}"' in keys and all(f'"{key}"' in keys for key in FAULTS)
  alerts = json.loads((ROOT / "openpilot/selfdrive/selfdrived/alerts_offroad.json").read_text(encoding="utf-8"))
  assert alerts[ALERT]["text"] == "%1" and ALERT not in FAULTS
  assert [language(c) for c in ("zh-CHT", "main_zh-CHT", "ja", "main_en", None, b"zh-CHT")] == ["zh-TW", "zh-TW", "ja", "en", "en", "zh-TW"] and set(NOTICE) == {"zh-TW", "en", "ja"}


EVENTS = [{"id": str(i), "time": 1000. + i, "what": what, "speed": speed, "segment": f"00000001--abc--{i}", "at": 12} for i, (what, speed) in
          enumerate([("brake", 25), ("steer", 62), ("steer", 88), ("off", 100), ("brake", 130)])]


@pytest.fixture
def driven(made):
  fleet, params, _, _ = made
  params["GitCommit"] = "3de00e7e6" + "0" * 31
  reasons = {"0": "brake", "1": "lane", "2": "fine", "4": "turn"}
  fleet.takeovers = lambda: (EVENTS, reasons)
  return fleet, params, reasons


def test_takeovers_only_after_the_owner_agreed(driven):
  fleet, params, reasons = driven
  fleet.answer(yes(), 1000.)
  assert fleet.report(1)["takeovers"] is None and fleet.next_clip(1000.) is None
  assert fleet.answer(yes(takeovers=True), 1001.) == 0  # told at once, only what comes after the consent
  rows = fleet.report(2)["takeovers"]
  assert sorted(map(str, rows)) == sorted(map(str, [["3de00e7", "steer", "lane", 2, 1], ["3de00e7", "steer", "fine", 2, 1], ["3de00e7", "off", None, 3, 1], ["3de00e7", "brake", "turn", 3, 1]]))
  assert "segment" not in json.dumps(rows) and "1001" not in json.dumps(rows)
  # An answer given later counts, and the version stays the one of the drive.
  params["GitCommit"], reasons["1"] = "f" * 40, "other"
  assert ["3de00e7", "steer", "other", 2, 1] in fleet.report(3)["takeovers"]
  fleet.answer(yes(), 1002.)
  assert fleet.report(4)["takeovers"] is None
  fleet.answer(yes(takeovers=True), 5000.)
  assert fleet.report(5)["takeovers"] == []


def test_clips_need_a_reason_and_their_own_consent(driven):
  fleet, params, _ = driven
  fleet.answer(yes(takeovers=True), 0.)
  assert fleet.next_clip(2000.) is None
  fleet.answer(yes(takeovers=True, clips=True), 0.)
  given = []
  while found := fleet.next_clip(2000.):
    match = CLIP.fullmatch(found[1])
    assert match and "1004" not in found[1]
    given.append((found[0]["id"], *match.groups()[1:]))
    fleet.sent(found[0], 2000.)
  assert given == [("4", "turn", "brake", "130", "12", "3de00e7"), ("1", "lane", "steer", "62", "12", "3de00e7"), ("0", "brake", "brake", "25", "12", "3de00e7")]
  fleet.memory["sent"] = {}
  params[KEY] = False
  assert fleet.next_clip(2000.) is None


def test_only_a_few_clips_a_day(driven):
  fleet, _, _ = driven
  fleet.takeovers = lambda: ([{**EVENTS[0], "id": str(i)} for i in range(20)], {str(i): "lane" for i in range(20)})
  fleet.answer(yes(clips=True), 0.)
  for day, count in ((1, 5), (2, 5)):
    given = 0
    while found := fleet.next_clip(day * 90000.):
      fleet.sent(found[0], day * 90000.)
      given += 1
    assert given == count


def test_giving_a_clip(driven, tmp_path, monkeypatch):
  fleet, _, _ = driven
  from openpilot.sunnypilot.formosalink import fleet as module
  from openpilot.sunnypilot.formosalink import support, takeover_clip
  sent, parked, stop = [], [True], threading.Event()
  monkeypatch.setattr(module, "recording", lambda segment: None if segment.endswith("--4") else tmp_path / "x")
  monkeypatch.setattr(takeover_clip, "make", lambda path, out, stopped: out.write(b"clip"))
  monkeypatch.setattr(support, "upload", lambda session, identity, key, stream, name, kind, job, parked, stop: sent.append((stream.read(), name, kind, job)))
  fleet.answer(yes(clips=True), 0.)
  parked[0] = False
  module.give(fleet, None, {}, None, lambda: parked[0], stop, 2000.)
  assert not sent
  parked[0] = True
  for _ in range(4):  # the newest is gone, two are left
    module.give(fleet, None, {}, None, lambda: parked[0], stop, 2000.)
  assert [(data, CLIP.fullmatch(name)[2], kind, job) for data, name, kind, job in sent] == [(b"clip", "lane", "clip", None), (b"clip", "brake", "clip", None)]


def test_open_and_foreign_recordings_are_left_alone(tmp_path):
  from openpilot.sunnypilot.formosalink.fleet import recording
  folder = tmp_path / "00000001--abc--1"
  folder.mkdir()
  assert recording(folder.name, tmp_path) is None
  (folder / "rlog.zst").write_bytes(b"x")
  assert recording(folder.name, tmp_path) == folder / "rlog.zst"
  (folder / "rlog.lock").write_bytes(b"")
  assert recording(folder.name, tmp_path) is None and recording("gone--1", tmp_path) is None


def test_a_clip_has_only_listed_numbers():
  """Built from messages that hold every secret there is a place for."""
  capnp, zstandard = pytest.importorskip("capnp"), pytest.importorskip("zstandard")
  import io

  from openpilot.sunnypilot.formosalink import takeover_clip
  cereal = ROOT / "openpilot/cereal"
  schema = capnp.SchemaParser().load(str(cereal / "log.capnp"), imports=[str(cereal), str(ROOT / "opendbc_repo/opendbc/car")])
  secret, date = "SECRET-7731", 1_798_736_615_123

  def event(kind, time=5 * 10**9, **values):
    return schema.Event.new_message(logMonoTime=time, valid=True, **{kind: values}).to_bytes()
  source = b"".join([
    event("initData", gitCommit="a" * 40, dongleId=secret, params={"entries": [{"key": "Ev6AngleServo", "value": b"1"}, {"key": "CarVin", "value": secret.encode()},
                                                                             {"key": "NNFF", "value": secret.encode()}, {"key": "LastGPSPosition", "value": b"25.0478"}]}),
    event("carParams", carVin=secret, carFingerprint="KIA_EV6", mass=2000., carFw=[{"fwVersion": secret.encode()}]),
    event("carState", vEgo=12.5, logCarrot=secret, datetime=date, autoTurnSignalStatus=secret, vehicleGps={"latitude": 25.0478, "longitude": 121.5319}),
    event("carControl", latActive=True, orientationNED=[.1, .2, 1.234], assistantLaneSignalId=secret), event("controlsState", desiredCurvature=.01, steeringInfluence=secret),
    event("modelV2", frameId=7, alpamayoReasoning=secret, actionModelId=secret, meta={"desireLog": secret}),
    event("carrotMan", atcType="atc left", carrotCmd=secret, szPosRoadName=secret, xPosLat=25.0478, xPosLon=121.5319, remote=secret, xDistToTurn=80),
    event("carrotMan", atcType=secret), event("gpsLocationExternal", latitude=25.0478)])
  out = io.BytesIO()
  takeover_clip.write(io.BytesIO(source + b"\x01"), out, schema, zstandard.ZstdCompressor())
  clean = zstandard.ZstdDecompressor().stream_reader(out.getvalue()).read()
  assert secret.encode() not in clean and date.to_bytes(8, "little") not in clean
  for number in (25.0478, 121.5319, 1.234):
    assert struct.pack("<d", number) not in clean and struct.pack("<f", number) not in clean
  events = list(schema.Event.read_multiple_bytes(clean))
  assert [e.which() for e in events] == ["initData", "carParams", "carState", "carControl", "controlsState", "modelV2", "carrotMan", "carrotMan"]
  assert [(e.key, bytes(e.value)) for e in events[0].initData.params.entries] == [("Ev6AngleServo", b"1")]
  assert events[1].carParams.carFingerprint == "KIA_EV6" and events[2].carState.vEgo == 12.5 and events[6].carrotMan.atcType == "atc left" and events[7].carrotMan.atcType == ""
  assert all(e.logMonoTime == 10**9 for e in events)
  with pytest.raises(ValueError):
    takeover_clip.write(io.BytesIO(event("carState")), io.BytesIO(), schema, zstandard.ZstdCompressor())


def test_listed_fields_have_no_text():
  capnp = pytest.importorskip("capnp")
  from openpilot.sunnypilot.formosalink import takeover_clip as clip
  cereal = ROOT / "openpilot/cereal"
  schema = capnp.SchemaParser().load(str(cereal / "log.capnp"), imports=[str(cereal), str(ROOT / "opendbc_repo/opendbc/car")])
  fields = schema.Event.schema.fields

  def texts(node):
    kind = node.which()
    if kind in ("text", "data"):
      return True
    if kind == "list":
      return texts(node.list.elementType)
    return False
  for kind, names in (("carState", clip.CAR_STATE), ("carControl", clip.CAR_CONTROL), ("controlsState", clip.CONTROLS), ("liveParameters", clip.PARAMETERS), ("modelV2", clip.MODEL),
                      ("radarState", clip.RADAR), ("carrotMan", clip.NAVIGATION), ("carParams", [n for n in clip.CAR_PARAMS if n not in ("brand", "carFingerprint")])):
    known = fields[kind].schema.fields
    for name in names:
      if name in known and known[name].proto.which() == "slot":
        assert not texts(known[name].proto.slot.type), (kind, name)
      assert not re.search("gps|date|latitude|longitude|vin$", name, re.I), (kind, name)
