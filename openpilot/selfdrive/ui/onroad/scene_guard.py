"""An error while drawing the 3D view must not end the UI, which also shows the warnings. Display only."""
from functools import wraps
import time

import pyray as rl

from openpilot.system.hardware import PC

LIMIT = 5        # errors in a row before the camera view takes over
PAUSE = 15.      # s until the 3D view is tried again
LOG_EVERY = 10.  # s


class SceneGuard:
  def __init__(self, strict=PC):
    self.strict = strict   # tests and previews have to see the error
    self.errors, self.until, self.logged = 0, 0., -LOG_EVERY
    self.failing = None

  def tripped(self):
    return time.monotonic() < self.until

  def call(self, function, *args, **kwargs):
    name = function.__qualname__
    try:
      result = function(*args, **kwargs)
    except Exception:
      if self.strict:
        raise
      self._failed(name)
      return None
    if name == self.failing:
      self.errors = 0
    return result

  def _failed(self, name):
    from openpilot.common.swaglog import cloudlog
    now = time.monotonic()
    self.errors = self.errors + 1 if name == self.failing else 1
    self.failing = name
    if self.errors >= LIMIT:
      self.errors, self.until = 0, now + PAUSE
    if now - self.logged >= LOG_EVERY:
      self.logged = now
      cloudlog.exception(f'3D view: {name}')
    # What an interrupted drawing may have left behind
    rl.rl_set_texture(0)
    rl.rl_enable_backface_culling()


GUARD = SceneGuard()


def guarded(function):
  @wraps(function)
  def run(*args, **kwargs):
    return GUARD.call(function, *args, **kwargs)
  return run
