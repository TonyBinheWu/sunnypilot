"""The device's part in the maintainer's fleet overview: which car it is, the settings recommended for it, faults by kind and the last update.

Two more things only if the owner agreed to each on the website: how often the driver took over and why, and the recorded minute of a
takeover with a reason, without places, VIN, IDs, CAN and pictures (takeover_clip.py), for the fixed tests of new versions.

Paired cars take part unless the owner leaves here or on the website. Nothing but "may I" is sent before the server says that it wants more,
and only "no" after the owner has left. This channel only sends: there is nothing in the answer that changes the car.
"""
from collections import Counter
import io
import json
import logging
import os
from pathlib import Path
import re
import secrets
import tempfile
import threading
import time

from openpilot.sunnypilot.formosalink.fleet_protocol import BANDS, CAR, CLIP, MAX_TAKEOVERS, NAME, PURPOSE, REASONS, WHAT, private, validate_report

KEY = "FormosaLinkFleet"
ALERT = "Offroad_FleetJoined"
EVERY, LEFT, LOOK = 60., 900., 5.  # s between reports, between reports of a car that has left, between looks at the switch
RECOMMENDED_AGE = 600.
CLIPS_A_DAY, CLIP_PAUSE = 5, 3600.  # s after an upload that failed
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
  def __init__(self, directory, params, recommended, updated, tell, takeovers=lambda: ([], {})):
    """recommended() -> settings by name, only while parked; updated() -> time of the last update or None; tell() shows the notice, takeovers() -> (events, reasons by id)."""
    self.params, self.recommended, self.updated, self.tell = params, recommended, updated, tell
    self.path = Path(directory) / "fleet.json"
    self.wanted, self.targets, self.asked_at = False, None, None
    self.takeovers = takeovers
    self.memory = {"told": False, "takeovers": None, "clips": None, "versions": {}, "sent": {}}  # takeovers, clips: since when the owner agrees
    try:
      saved = json.loads(self.path.read_text())
      self.memory.update({k: saved[k] for k, v in self.memory.items() if k in saved and (v is None or type(saved[k]) is type(v))})
    except (OSError, ValueError, TypeError):
      pass

  @property
  def told(self):
    return self.memory["told"]

  def save(self):
    temporary = self.path.with_suffix(".tmp")
    temporary.write_text(json.dumps(self.memory))
    os.replace(temporary, self.path)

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

  def events(self, since):
    """Takeovers after the owner agreed. The version is the one that ran when this device first saw them."""
    rows, reasons = self.takeovers()
    first = min(at for at in (self.memory["takeovers"], self.memory["clips"]) if at is not None)
    rows = [r for r in rows if type(r.get("time")) in (int, float) and r["time"] >= first and r.get("what") in WHAT and type(r.get("speed")) is int]
    commit = self.params.get("GitCommit")
    commit = commit.decode(errors="replace") if isinstance(commit, bytes) else str(commit or "")
    running, known = commit[:7] if re.fullmatch(r"[0-9a-f]{40}", commit) else None, self.memory["versions"]
    versions = {r["id"]: known.get(r["id"], running) for r in rows}
    if versions != known:
      self.memory["versions"] = versions
      self.save()
    return [(r, versions[r["id"]], reasons.get(r["id"]) if reasons.get(r["id"]) in REASONS else None) for r in rows if r["time"] >= since]

  def counts(self):
    if self.memory["takeovers"] is None:
      return None
    found = Counter((version, r["what"], reason, min(BANDS - 1, max(0, r["speed"]) // 30)) for r, version, reason in self.events(self.memory["takeovers"]))
    return [[*key, count] for key, count in found.most_common(MAX_TAKEOVERS)]

  def next_clip(self, wall):
    """(event, name of the clip) that the owner wants to give, newest first, or None. At most a few a day."""
    if not (self.wanted and self.allowed()) or self.memory["clips"] is None or sum(wall - at < 86400 for at in self.memory["sent"].values()) >= CLIPS_A_DAY:
      return None
    for row, version, reason in reversed(self.events(self.memory["clips"])):
      if row["id"] in self.memory["sent"] or reason in (None, "fine") or row["what"] == "off" or not re.fullmatch(r"[0-9A-Za-z_-]+--\d+", str(row.get("segment") or "")):
        continue
      # The number of an event is its time. That stays here.
      name = f"takeover-{secrets.token_hex(6)}-{reason}-{row['what']}-{min(999, max(0, row['speed']))}-" + \
             f"{min(60, max(0, int(row.get('at') or 0)))}-{version or 'unknown'}.zst"
      return (row, name) if CLIP.fullmatch(name) else None
    return None

  def sent(self, row, wall):
    self.memory["sent"] = {**{k: v for k, v in self.memory["sent"].items() if k in self.memory["versions"]}, row["id"]: wall}
    self.save()

  def report(self, now):
    allowed, report = self.allowed(), None
    if allowed and self.wanted:
      self.read_recommended(now)
      report = {"car": self.car(), "recommended": self.targets, "faults": [kind for key, kind in FAULTS.items() if self.params.get(key)], "updated_at": self.updated()}
    return validate_report({"version": 2, "allowed": allowed, "report": report, "takeovers": self.counts() if report else None})

  def answer(self, reply, wall):
    """Seconds until the next report."""
    if not isinstance(reply, dict) or set(reply) != {"wanted", "takeovers", "clips"} or any(type(v) is not bool for v in reply.values()):
      raise ValueError("invalid fleet answer")
    allowed, first = self.allowed(), not self.wanted
    self.wanted = reply["wanted"] and allowed
    if self.wanted and not self.told:
      self.tell()
      self.memory["told"] = True
      self.save()
    agreed = False
    for key in ("takeovers", "clips"):
      on = self.wanted and reply[key]
      if on != (self.memory[key] is not None):
        self.memory[key], agreed = wall if on else None, on or agreed
        self.save()
    return LEFT if not allowed else 0. if self.wanted and (first or agreed) else EVERY


def last_update():
  """When the device last took an update from the public branch."""
  try:
    from openpilot.selfdrive.carrot.server.config import CARROT_GIT_STATE_PATH
    value = int(json.loads(Path(CARROT_GIT_STATE_PATH).read_bytes())["git_pull_time"])
    return value if 1_600_000_000 <= value <= 10_000_000_000 else None
  except Exception:  # noqa: BLE001 - never updated, or an unreadable record
    return None


def taken_over():
  from openpilot.selfdrive.navigation import takeovers
  return takeovers.rows(), takeovers.answers()


def recording(segment, root=None):
  """The closed recording of that minute, or None if it is gone."""
  if root is None:
    from openpilot.selfdrive.carrot.server.config import DASHCAM_ROOT as root
  folder = Path(root) / segment
  try:
    if folder.is_symlink() or any(name.endswith(".lock") for name in os.listdir(folder)):
      return None
    path = folder / "rlog.zst"
    return path if path.is_file() and not path.is_symlink() and path.stat().st_size < 96 * 2**20 else None
  except OSError:
    return None


def give(fleet, session, identity, private_key, parked, stop, wall):
  """Sends one clip while parked. A recording that is gone or cannot be used is not tried again."""
  found = fleet.next_clip(wall)
  if found is None or not parked():
    return
  row, name = found
  path = recording(row["segment"])
  if path is None:
    fleet.sent(row, 0.)
    return
  from openpilot.sunnypilot.formosalink.support import upload
  from openpilot.sunnypilot.formosalink.takeover_clip import make
  with tempfile.TemporaryFile(dir=fleet.path.parent) as clip:
    try:
      make(path, clip, lambda: stop.is_set() or not parked())
    except InterruptedError:
      return
    except Exception as exc:  # noqa: BLE001 - a damaged recording
      log.info("Clip unusable (%s)", type(exc).__name__)
      fleet.sent(row, 0.)
      return
    clip.seek(0, io.SEEK_SET)
    # The owner may have changed their mind in the meantime.
    if fleet.next_clip(wall) and fleet.next_clip(wall)[0]["id"] == row["id"]:
      upload(session, identity, private_key, clip, name, "clip", None, parked, stop)
      fleet.sent(row, wall)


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
    fleet = Fleet(directory, params, lambda: page.ask("GET", "/api/intro/recommended")["targets"], last_update, tell, taken_over)
    clip_at = 0.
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
          pause = fleet.answer(response.json(), time.time())  # noqa: TID251 - compared with the times of the takeovers
      except Exception as exc:  # noqa: BLE001 - not paired yet, or no network
        log.info("Fleet unavailable (%s)", type(exc).__name__)
      if sent and pause and time.monotonic() >= clip_at:
        try:
          give(fleet, cloud, identity, private_key, lambda: params.get_bool("IsOffroad") and fleet.allowed(), stop, time.time())  # noqa: TID251
        except Exception as exc:  # noqa: BLE001
          clip_at = time.monotonic() + CLIP_PAUSE
          log.info("Clip not sent (%s)", type(exc).__name__)
      # The switch works at once, not with the next report.
      until = time.monotonic() + pause
      while not stop.is_set() and time.monotonic() < until and (sent is None or fleet.allowed() == sent):
        stop.wait(LOOK)


def start(directory, stop):
  thread = threading.Thread(target=run, args=(directory, stop), name="formosalink-fleet", daemon=True)
  thread.start()
  return thread
