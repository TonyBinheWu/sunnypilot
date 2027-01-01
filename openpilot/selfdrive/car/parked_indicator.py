"""Short-lived requests of the indicator buttons on the vehicle settings page, parked or driving."""
import math
import time
from pathlib import Path

from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

ROOT = Path("/dev/shm/carrot-parked-indicator")
FLASH_COUNT = 7
DURATION = 10.  # hard request deadline, including ECU setup
ACCEPT_WINDOW = .5


class ParkedIndicator:
  def __init__(self, root=ROOT):
    self.root = root
    self.started = time.monotonic()
    self.seen = None
    self.auto = False  # whether the last one came from the car itself

  def take(self, now):
    message = read_json(self.root / "request.json", {})
    if not isinstance(message, dict):
      return None
    stamp, side = message.get("stamp"), message.get("side")
    if type(stamp) not in (float, int) or not math.isfinite(stamp) or side not in ("left", "right"):
      return None
    if self.seen == stamp or stamp < self.started or not 0 <= now - stamp < ACCEPT_WINDOW:
      return None
    self.seen = stamp
    self.auto = message.get("auto") is True
    return stamp, side

  def finish(self, stamp, observed, reason, *, flashes, stock_restored=False):
    try:
      receipt = {"stamp": stamp, "observed": observed, "reason": reason, "flashes": flashes}
      if stock_restored:
        receipt["stockRestored"] = True
      atomic_json(self.root / "lamp.json", receipt)
    except OSError:
      pass

  def progress(self, report, reason=None):
    """How far the indicator of a press while driving is. A reason ends it."""
    try:
      atomic_json(self.root / "drive.json", {**report, "done": reason is not None, "reason": reason})
    except OSError:
      pass

  def reply(self, stamp, accepted, reason=None, *, setting=None, gear=None, mode=None):
    try:
      receipt = {"stamp": stamp, "accepted": accepted, "reason": reason}
      if mode is not None:
        receipt["mode"] = mode
      if not accepted:
        if setting is not None:
          receipt["testSetting"] = setting
        if gear is not None:
          receipt["gear"] = gear
      atomic_json(self.root / "reply.json", receipt)
    except OSError:
      pass
