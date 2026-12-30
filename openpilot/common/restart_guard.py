"""When the device may restart, and the note an automatic update leaves for the power timer."""
import os
from pathlib import Path
import threading
import time

from openpilot.common.forced_offroad import fresh, parked_reason, toggle_reason

SERVICES = ("deviceState", "pandaStates", "carState", "carControl", "selfdriveState")
UPDATE_RESTART_PATH = Path("/data/carrot_update_restart")
WAIT_S = 1.2
MESSAGE = "Stop the car and shift to P before restarting"


def ignition_off(sm, now=None) -> bool:
  """The car is switched off, seen live. A paused drive with the ignition on does not count."""
  now = time.monotonic() if now is None else now
  if not fresh(sm, "deviceState", 2.5, now) or sm["deviceState"].started or not fresh(sm, "pandaStates", 2.5, now):
    return False
  if any(p.ignitionLine or p.ignitionCan for p in sm["pandaStates"]):
    return False
  return not fresh(sm, "carState", 0.5, now) or not parked_reason(sm, now)


def restart_reason(sm, now=None) -> str:
  """Empty when a restart is fine: the car is off, or it stands still in P with nothing engaged."""
  now = time.monotonic() if now is None else now
  # Without a live device state the manager is not running, so nothing is driving. A restart is then the way out.
  if not fresh(sm, "deviceState", 2.5, now) and not fresh(sm, "carState", 0.5, now):
    return ""
  ignition = fresh(sm, "pandaStates", 2.5, now) and any(p.ignitionLine or p.ignitionCan for p in sm["pandaStates"])
  if fresh(sm, "deviceState", 2.5, now) and not sm["deviceState"].started and not ignition:
    return ""
  return toggle_reason(sm, active=True, now=now)


class RestartGuard:
  def __init__(self, sm=None):
    self.sm = sm
    self.lock = threading.Lock()

  def reason(self) -> str:
    with self.lock:
      if self.sm is None:
        if not Path("/AGNOS").exists() and not Path("/TICI").exists():
          return ""
        try:
          from openpilot.cereal import messaging
        except ImportError:  # native messaging is not built, so nothing drives either
          return ""
        self.sm = messaging.SubMaster(list(SERVICES))
      # The first messages after connecting need a moment. Every try reads live state.
      end = time.monotonic() + WAIT_S
      while True:
        self.sm.update(50)
        now = time.monotonic()
        reason = restart_reason(self.sm, now)
        settled = fresh(self.sm, "deviceState", 2.5, now) and not reason.endswith("_unavailable")
        if now >= end or settled:
          return reason


_guard = RestartGuard()


def restart_block() -> str:
  return _guard.reason()


def mark_update_restart(path=UPDATE_RESTART_PATH) -> None:
  with open(path, "w") as f:
    f.flush()
    os.fsync(f.fileno())


def take_update_restart(path=UPDATE_RESTART_PATH) -> bool:
  """Once: this boot follows an update applied after a drive, so the usual time until power off still counts."""
  try:
    os.unlink(path)
    return True
  except OSError:
    return False
