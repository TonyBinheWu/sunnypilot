"""An isolated, version-pinned runtime with two shared camera buffers and one in-flight request."""
import mmap
from multiprocessing.connection import Connection
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

from openpilot.common import sunny_models as catalog, openpilot10_models as op10
from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

INFERENCE_TIMEOUT = .15
# One late request may drain before the first publishable eGPU result.
STARTUP_DRAIN_TIMEOUT = .35


def read_responses(connection, responses):
  # Connection.poll() signals the first bytes of a packet. A partial pickle
  # must not leave the driving loop blocked in recv() past its deadline.
  try:
    while True:
      ok, value = connection.recv()
      responses.put((ok, value))
      if not ok:
        return
  except Exception as exc:
    responses.put((False, f'sunnypilot worker response failed: {exc!r}'))


class SunnyModelState:
  frame_offset = 0
  springbok = False
  completed_frames = 0
  signal_shadow = None
  sampled_camera = False
  waiting_for_tw_projection = False
  held_output = False
  vision_input_names = ('img', 'big_img')

  def __init__(self, width, height, key, *, parked_test=False):
    entry = catalog.catalog()[key]
    self.usbgpu = entry['big']
    self.springbok = key == op10.SPRINGBOK
    self.prime_pending = self.springbok
    if parked_test and not self.springbok:
      raise ValueError('Powered Park test only supported for Springbok')
    parked_args = ['--parked-test'] if parked_test else []
    self.startup_grace_available = self.usbgpu and not self.springbok
    self.drain_deadline = None
    # The selector remembers the chosen label. The worker and modelV2 report the model actually loaded.
    self.key = entry.get('source_key', key)
    self.sampled_camera = 'camera_view' in entry
    self.waiting_for_tw_projection = self.sampled_camera or key in op10.MODELS
    self.speed_width = entry.get('speed_width', 0)
    self.projection_start = None
    self.process = self.shared = self.connection = None
    self.stride, y_height, uv_height, self.size = get_nv12_info(width, height)
    if key in op10.MODELS:
      self.frame_offset = op10.HOST_HEADER
      self.size = self.stride * (y_height + uv_height)
    self.dims, self.uv_offset = (width, height), self.stride * y_height
    try:
      with tempfile.TemporaryFile() as f:
        length = self.frame_offset + self.size * 2
        f.truncate(length)
        self.shared = mmap.mmap(f.fileno(), length)
        a, b = socket.socketpair()
        with a, b:
          self.connection = Connection(a.detach())
          self.process = subprocess.Popen([sys.executable, '-m', 'openpilot.selfdrive.modeld.sunny_worker', self.key,
                                           str(width), str(height), str(b.fileno()), str(f.fileno()), str(os.getpid()), *parked_args],
                                          pass_fds=(b.fileno(), f.fileno()))
        self.responses = queue.SimpleQueue()
        threading.Thread(target=read_responses, args=(self.connection, self.responses), daemon=True).start()
        self.views = dict.fromkeys(self.receive(105))
    except BaseException:
      self.close()
      raise

  def receive(self, timeout):
    try:
      ok, result = self.responses.get(timeout=timeout)
    except queue.Empty:
      raise TimeoutError('sunnypilot model response timed out') from None
    if not ok:
      raise RuntimeError(result)
    return result

  def prime_after_standby(self):
    """Refresh cold USB and QCOM queues before accepting any camera input."""
    if not self.prime_pending:
      return False
    try:
      self.connection.send('prime')
      if self.receive(.5) != 'primed':
        raise RuntimeError('Unexpected Springbok startup response')
    except BaseException:
      self.close()
      raise
    self.prime_pending = False
    return True

  def reset(self):
    if self.drain_deadline is not None:
      self.receive(max(0., self.drain_deadline - time.monotonic()))
      self.drain_deadline = None
    self.connection.send('reset')
    self.receive(2)
    if self.sampled_camera or self.frame_offset:
      self.waiting_for_tw_projection = True
      self.projection_start = None

  def run(self, bufs, transforms, inputs, prepare_only):
    try:
      started = time.monotonic() if self.springbok else None
      if self.waiting_for_tw_projection:
        # modeld initializes both transforms to zero before the first calibration message.
        if not all(np.any(transforms[k]) for k in self.vision_input_names):
          if self.projection_start is None:
            self.projection_start = time.monotonic()
          if time.monotonic() - self.projection_start >= 2.:
            raise TimeoutError('Selected model missing camera calibration')
          return None
        self.waiting_for_tw_projection = False
      if self.drain_deadline is not None:
        if time.monotonic() >= self.drain_deadline:
          raise TimeoutError('sunnypilot eGPU startup inference timed out')
        try:
          self.receive(0)  # Propagate worker errors; discard the old frame's prediction.
        except TimeoutError:
          return None  # The worker still owns both shared camera buffers.
        self.drain_deadline = None
        prepare_only = True  # Advance history on the current cameras before publishing.
      for i, key in enumerate(self.vision_input_names):
        buf = bufs[key]
        if (buf.width, buf.height) != self.dims or buf.stride != self.stride or buf.uv_offset != self.uv_offset:
          raise ValueError('Unexpected NV12 camera layout')
        data = np.frombuffer(buf.data, np.uint8, count=self.size)
        np.frombuffer(self.shared, np.uint8, self.size, self.frame_offset + i * self.size)[:] = data
      self.connection.send((transforms, inputs))
      try:
        if started is None:
          result = self.receive(INFERENCE_TIMEOUT)
        else:
          deadline = started + .035
          remaining = deadline - time.monotonic()
          try:
            result = self.receive(max(0., remaining))
          except TimeoutError as exc:
            raise TimeoutError(f'Springbok 35 ms timeout after {self.completed_frames} frames, '
                               f'copy and dispatch {(0.035-remaining)*1000:.2f} ms') from exc
          if time.monotonic() > deadline:
            raise TimeoutError('Springbok frame exceeded 35 ms')
      except TimeoutError:
        if not self.startup_grace_available:
          raise
        self.startup_grace_available = False
        self.drain_deadline = time.monotonic() + STARTUP_DRAIN_TIMEOUT
        log_event('sunny_startup_frame_late', model=self.key)
        return None
      if self.springbok:
        self.completed_frames += 1
      if not prepare_only:
        self.startup_grace_available = False
      return None if prepare_only else result
    except BaseException:
      self.close()
      raise

  def close(self):
    if self.process is not None:
      self.process.kill()
      try:
        self.process.wait(timeout=.1)
      except subprocess.TimeoutExpired:
        import threading
        threading.Thread(target=self.process.wait, daemon=True).start()
      self.process = None
    if self.connection is not None:
      self.connection.close()
      self.connection = None
    if self.shared is not None:
      self.shared.close()
      self.shared = None
