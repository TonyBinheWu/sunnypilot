"""Size of the eGPU sign at the top right, set in the web page or the cockpit app and followed while it is being changed."""
import json
from pathlib import Path
import time

MINIMUM, MAXIMUM = 60, 220  # percent. Larger would cover the C4 navigation notice.
POLL = .15  # s


class GpuIconSize:
  def __init__(self, path=None):
    if path is None:
      from openpilot.selfdrive.carrot.server.config import CARROT_WEB_SETTINGS_PATH as path
    self.path = Path(path)
    self.stamp = None
    self.due = 0.
    self.value = 1.

  def scale(self, now=None):
    now = time.monotonic() if now is None else now
    if now >= self.due:
      self.due = now + POLL
      try:
        stat = self.path.stat()
        stamp = stat.st_mtime_ns, stat.st_ino
        if stamp != self.stamp:
          percent = int(json.loads(self.path.read_bytes()).get("device_gpu_icon_size", 100))
          self.value = max(MINIMUM, min(MAXIMUM, percent)) / 100
          self.stamp = stamp
      except FileNotFoundError:
        self.stamp, self.value = None, 1.
      except (OSError, ValueError, AttributeError, TypeError):
        pass  # keep the last size
    return self.value
