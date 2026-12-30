"""A speed limit sign that the road camera read several times alike, for the displays of the device and the cockpit.

Written by camera_speed_sign.py only while ShowCameraSpeedSign is on. The planner does not read this.
"""
import json
import os
from pathlib import Path
import time

PATH = Path('/dev/shm/carrot_camera_sign.json')
AGREE, WITHIN = 3, 2.   # readings of one value, s
HOLD = 40.              # s, roads change


class Confirm:
  """Tells a value once enough readings in a row agree."""
  def __init__(self):
    self.value, self.times = None, []

  def update(self, kph, now):
    if kph is None:
      return None
    if kph != self.value:
      self.value, self.times = kph, []
    self.times = [t for t in self.times if now - t <= WITHIN] + [now]
    return kph if len(self.times) >= AGREE else None


def write(kph, now, path=PATH):
  temporary = path.with_suffix('.tmp')
  temporary.write_text(json.dumps({'kph': int(kph), 'at': now}), encoding='utf-8')
  os.replace(temporary, path)


class CameraSign:
  """What a display shows now. Looks at the file twice a second at most."""
  def __init__(self, path=PATH):
    self.path, self.looked, self.sign = path, None, None

  def read(self, now=None):
    now = time.monotonic() if now is None else now
    if self.looked is None or not 0 <= now - self.looked < .5:
      self.looked = now
      try:
        value = json.loads(self.path.read_text(encoding='utf-8'))
        self.sign = int(value['kph']), float(value['at'])
      except (OSError, ValueError, KeyError, TypeError):
        self.sign = None
    return self.sign[0] if self.sign and 20 <= self.sign[0] <= 120 and 0 <= now - self.sign[1] < HOLD else None
