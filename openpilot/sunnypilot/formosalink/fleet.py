"""The device's part in the maintainer's fleet overview: which car it is, the settings recommended for it, faults by kind and the last update.

Paired cars take part unless the owner leaves here or on the website. Nothing but "may I" is sent before the server says that it wants more,
and only "no" after the owner has left. This channel only sends: there is nothing in the answer that changes the car.
"""
import json
import logging
import os
from pathlib import Path
import threading
import time

from openpilot.sunnypilot.formosalink.fleet_protocol import CAR, NAME, PURPOSE, private, validate_report

KEY = "FormosaLinkFleet"
ALERT = "Offroad_FleetJoined"
EVERY, LEFT, LOOK = 60., 900., 5.  # s between reports, between reports of a car that has left, between looks at the switch
RECOMMENDED_AGE = 600.
FAULTS = {
  "Offroad_CarUnrecognized": "car_unrecognized", "Offroad_CarrotAutoUpdateFailed": "auto_update", "Offroad_UpdateFailed": "update",
  "Offroad_TemperatureTooHigh": "too_hot", "Offroad_Recalibration": "recalibration", "Offroad_DriverMonitoringUncertain": "driver_camera",
  "Offroad_ExcessiveActuation": "excessive_actuation",
}
NOTICE = {
  "zh-TW": "這台車已加入車隊管理中心。維護者可以看到車型、版本、狀態、錯誤種類和設定值，看不到位置、VIN 和影片，也不能修改。不想加入，請到 FormosaLink 的「車隊」關閉。",
  "en": "This car has joined the fleet overview. The maintainer sees the car model, version, status, kinds of faults and settings, but no location, VIN or video, and cannot change anything. " +
        "To leave, open Fleet in FormosaLink.",
  "ja": "この車両は車両管理センターに参加しました。管理者は車種、バージョン、状態、エラーの種類、設定値を確認できます。位置、VIN、映像は見えず、変更もできません。参加しない場合は FormosaLink の「車両管理」でオフにしてください。",
}
log = logging.getLogger("formosalink-fleet")


def language(code):
  code = code.decode() if isinstance(code, bytes) else str(code or "")
  code = code.removeprefix("main_")
  return "zh-TW" if code in ("zh-CHT", "zh-TW", "zh-Hant") else "ja" if code == "ja" else "en"


class Fleet:
  def __init__(self, directory, params, recommended, updated, tell):
    """recommended() -> settings by name, only while parked; updated() -> time of the last update or None; tell() shows the notice."""
    self.params, self.recommended, self.updated, self.tell = params, recommended, updated, tell
    self.path = Path(directory) / "fleet.json"
    self.wanted, self.targets, self.asked_at = False, None, None
    try:
      self.told = json.loads(self.path.read_text())["told"] is True
    except (OSError, ValueError, KeyError, TypeError):
      self.told = False

  def allowed(self):
    return bool(self.params.get_bool(KEY))

  def car(self):
    name = self.params.get("CarName")
    name = name.decode(errors="replace") if isinstance(name, bytes) else name
    return name if isinstance(name, str) and CAR.fullmatch(name) and name != "MOCK" else None

  def read_recommended(self, now):
    if self.asked_at is not None and now - self.asked_at < RECOMMENDED_AGE:
      return
    try:
      found = {k: v for k, v in self.recommended().items() if NAME.fullmatch(k) and not private(k) and type(v) in (bool, int)}
      self.targets, self.asked_at = found, now
    except Exception as exc:  # noqa: BLE001 - only answered while parked, the last answer stays
      log.debug("Recommendation unavailable (%s)", type(exc).__name__)

  def report(self, now):
    allowed, report = self.allowed(), None
    if allowed and self.wanted:
      self.read_recommended(now)
      report = {"car": self.car(), "recommended": self.targets, "faults": [kind for key, kind in FAULTS.items() if self.params.get(key)], "updated_at": self.updated()}
    return validate_report({"version": 1, "allowed": allowed, "report": report})

  def answer(self, reply):
    """Seconds until the next report."""
    if not isinstance(reply, dict) or set(reply) != {"wanted"} or type(reply["wanted"]) is not bool:
      raise ValueError("invalid fleet answer")
    allowed, first = self.allowed(), not self.wanted
    self.wanted = reply["wanted"] and allowed
    if self.wanted and not self.told:
      self.tell()
      temporary = self.path.with_suffix(".tmp")
      temporary.write_text('{"told":true}')
      os.replace(temporary, self.path)
      self.told = True
    return LEFT if not allowed else 0. if self.wanted and first else EVERY


def last_update():
  """When the device last took an update from the public branch."""
  try:
    from openpilot.selfdrive.carrot.server.config import CARROT_GIT_STATE_PATH
    value = int(json.loads(Path(CARROT_GIT_STATE_PATH).read_bytes())["git_pull_time"])
    return value if 1_600_000_000 <= value <= 10_000_000_000 else None
  except Exception:  # noqa: BLE001 - never updated, or an unreadable record
    return None


def run(directory, stop):
  import requests
  from openpilot.common.params import Params
  from openpilot.sunnypilot.formosalink.identity import read
  from openpilot.sunnypilot.formosalink.portal import LocalPage
  from openpilot.sunnypilot.formosalink.protocol import sign
  from openpilot.sunnypilot.formosalink.service_policy import self_hosted_origin
  params = Params()

  def tell():
    from openpilot.selfdrive.selfdrived.alertmanager import set_offroad_alert
    set_offroad_alert(ALERT, True, extra_text=NOTICE[language(params.get("LanguageSetting"))])

  with requests.Session() as cloud, requests.Session() as local:
    local.trust_env = False
    page = LocalPage(local)
    fleet = Fleet(directory, params, lambda: page.ask("GET", "/api/intro/recommended")["targets"], last_update, tell)
    while not stop.is_set():
      pause, sent = EVERY, None
      try:
        identity, private_key, _ = read(directory)
        report = fleet.report(time.monotonic())
        sent = report["allowed"]
        response = cloud.post(self_hosted_origin(identity["origin"]) + "/api/v1/agent/fleet", json=sign(private_key, identity["device_id"], PURPOSE, report), timeout=8)
        if response.status_code == 404:  # an older server
          pause = LEFT
        else:
          response.raise_for_status()
          if len(response.content) > 1024:
            raise ValueError("oversized answer")
          pause = fleet.answer(response.json())
      except Exception as exc:  # noqa: BLE001 - not paired yet, or no network
        log.info("Fleet unavailable (%s)", type(exc).__name__)
      # The switch works at once, not with the next report.
      until = time.monotonic() + pause
      while not stop.is_set() and time.monotonic() < until and (sent is None or fleet.allowed() == sent):
        stop.wait(LOOK)


def start(directory, stop):
  thread = threading.Thread(target=run, args=(directory, stop), name="formosalink-fleet", daemon=True)
  thread.start()
  return thread
