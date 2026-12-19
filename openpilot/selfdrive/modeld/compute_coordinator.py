"""C4 compute coordination. Host-only, independent of the selected tinygrad version."""
from dataclasses import dataclass
from pathlib import Path
import os
import sys
import threading

OWNER = Path('/tmp/carrot-precompiled-gpu.lock')
POWER_TRIP = Path('/dev/shm/carrot-chestnut-power-trip')
FRAME_SECONDS = .050


@dataclass(frozen=True)
class Backend:
  transport: str
  output: str
  isolated: bool = True


# Describes execution contracts, never grants install, planner or control permission.
BACKENDS = {
  'comma': Backend('local-nv12', 'model', False),
  'compiled': Backend('shared-tensors', 'model'),
  'sunny': Backend('shared-nv12', 'model'),
  'alpamayo': Backend('ram-history', 'trajectory'),
}


class GpuOwner:
  """An OS lease for the lifetime of the USB context, including abnormal teardown."""
  def __init__(self):
    self.file = None
    self.identity = None
    self.lock = threading.Lock()

  def acquire(self, backend):
    if backend not in BACKENDS:
      raise ValueError('Unsupported eGPU backend')
    if sys.platform != 'linux':
      return
    import fcntl
    with self.lock:
      if POWER_TRIP.exists():
        raise RuntimeError('Chestnut interlock: latched')
      identity = os.getpid(), backend
      if self.file is not None:
        if not BACKENDS[backend].isolated and self.identity == identity:
          return  # A startup retry in the same legacy process keeps its existing context.
        raise RuntimeError('previous eGPU worker is still exiting')
      handle = OWNER.open('a')
      try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
      except BlockingIOError as exc:
        handle.close()
        raise RuntimeError('previous eGPU worker is still exiting') from exc
      except BaseException:
        handle.close()
        raise
      self.file, self.identity = handle, identity


owner = GpuOwner()


class SceneAdmission:
  """Low-priority CPU work follows completed driving frames. No queries to the USB owner."""
  def __init__(self):
    self.last = None
    self.resume = 0.
    self.allowed = False

  def update(self, now, stamp, model):
    if model is None or not 0 <= now-stamp < .15:
      self.allowed = False
      self.last = None
      self.resume = now + 1.
      return False
    key = model.visionCompute, model.actionModelSource, model.actionModelId
    if (self.last is None or self.last != key or not 0 < model.modelExecutionTime <= FRAME_SECONDS - .003
        or not 0 <= model.frameDropPerc < 1.):
      self.resume = now + 1.
    self.last = key
    self.allowed = now >= self.resume
    return self.allowed
