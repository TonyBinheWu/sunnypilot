"""Sizes of the eGPU sign and of the steering wheel, set in the web page or the cockpit app and followed while they are being changed."""
import json
from pathlib import Path
import time

MINIMUM, MAXIMUM = 60, 220  # percent. Larger would cover the C4 navigation notice.
WHEEL_MAXIMUM = 180  # beside the eGPU sign on the C3X, above the limit sign on the C4
POLL = .15  # s


def percent(values, key, maximum):
  return max(MINIMUM, min(maximum, int(values.get(key, 100)))) / 100


class GpuIconSize:
  def __init__(self, path=None):
    if path is None:
      from openpilot.selfdrive.carrot.server.config import CARROT_WEB_SETTINGS_PATH as path
    self.path = Path(path)
    self.stamp = None
    self.due = 0.
    self.value = self.wheel_value = 1.

  def wheel(self, now=None):
    self.scale(now)
    return self.wheel_value

  def scale(self, now=None):
    now = time.monotonic() if now is None else now
    if now >= self.due:
      self.due = now + POLL
      try:
        stat = self.path.stat()
        stamp = stat.st_mtime_ns, stat.st_ino
        if stamp != self.stamp:
          values = json.loads(self.path.read_bytes())
          self.value, self.wheel_value = percent(values, "device_gpu_icon_size", MAXIMUM), percent(values, "device_wheel_icon_size", WHEEL_MAXIMUM)
          self.stamp = stamp
      except FileNotFoundError:
        self.stamp, self.value, self.wheel_value = None, 1., 1.
      except (OSError, ValueError, AttributeError, TypeError):
        pass  # keep the last size
    return self.value
