"""An isolated, version-pinned runtime with two shared camera buffers and one in-flight request."""
from contextlib import nullcontext
import mmap
from multiprocessing.connection import Connection
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

from openpilot.common import sunny_models as catalog, openpilot10_models as op10
from openpilot.common.egpu_diagnostics import watchdog_reason
from openpilot.selfdrive.modeld.compute_coordinator import FRAME_SECONDS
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
  output_slot = None
  frame_offset = 0
  copy_bytes = None
  springbok = False
  signal_shadow = None
  sampled_camera = False
  waiting_for_tw_projection = False
  held_output = False
  vision_input_names = ('img', 'big_img')

  def __init__(self, width, height, key, *, parked_test=False):
    entry = catalog.catalog()[key]
    self.usbgpu = entry['big']
    self.springbok = key == op10.SPRINGBOK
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
      from openpilot.selfdrive.modeld.egpu_output_slot import CAPACITY, VERSION, OutputSlot
      use_slot = self.usbgpu and not os.getenv('SEND_RAW_PRED')
      with tempfile.TemporaryFile() as f, (tempfile.TemporaryFile() if use_slot else nullcontext()) as results:
        result_args, descriptors = [], ()
        if results is not None:
          results.truncate(CAPACITY)
          result_args = ['--output-slot', str(results.fileno())]
          descriptors = (results.fileno(),)
        length = self.frame_offset + self.size * 2
        f.truncate(length)
        self.shared = mmap.mmap(f.fileno(), length)
        a, b = socket.socketpair()
        with a, b:
          self.connection = Connection(a.detach())
          self.process = subprocess.Popen([sys.executable, '-m', 'openpilot.selfdrive.modeld.sunny_worker', self.key,
                                           str(width), str(height), str(b.fileno()), str(f.fileno()), str(os.getpid()), *result_args, *parked_args],
                                          pass_fds=(b.fileno(), f.fileno(), *descriptors))
        self.responses = queue.SimpleQueue()
        threading.Thread(target=read_responses, args=(self.connection, self.responses), daemon=True).start()
        ready = self.receive(105)
        if type(ready) is tuple and len(ready) == 3 and ready[0] == VERSION:
          if not result_args:
            raise ValueError('Unrequested eGPU output slot')
          _, ready, spec = ready
          self.output_slot = OutputSlot(results.fileno(), spec, writer=False)
        self._accept_layout(ready, self.stride * (y_height + uv_height))
        if self.usbgpu:
          log_event('sunny_output_transport', model=self.key, protocol=VERSION if self.output_slot else 'connection')
    except BaseException:
      self.close()
      raise

  def _accept_layout(self, ready, planes):
    if isinstance(ready, dict) and 'plane_bytes' in ready:
      count = ready['plane_bytes']
      if (set(ready) != {'views', 'plane_bytes'} or type(count) is not int or count != planes or self.frame_offset or
          not 0 < count <= self.size or 2 * self.size > len(self.shared)):
        raise ValueError('Invalid shared NV12 plane layout')
      self.copy_bytes = count
      ready = ready['views']
    elif isinstance(ready, dict):
      offset = ready['packet_offset']
      if (not self.usbgpu or self.sampled_camera or self.frame_offset or type(offset) is not int or
          not 0 <= offset <= 65536 or offset + 2 * planes > len(self.shared)):
        raise ValueError('Invalid shared NV12 packet layout')
      self.frame_offset, self.size = offset, planes
      ready = ready['views']
    self.views = dict.fromkeys(ready)

  def _check_watchdog_exit(self, response=None):
    if self.process is None:
      return
    status = self.process.poll()
    # Pipe closure may race waitpid. Never delay fallback to wait for exit.
    if self.usbgpu and status in (None, 0, 78) and (reason := watchdog_reason(self.process.pid)):
      detail = ''
      if reason == 'late check' and isinstance(response, str) and len(response) < 200:
        timing = re.fullmatch(r'Chestnut interlock: late power check \((total_us=\d+ sample_us=\d+ smu_us=\d+ derate_us=\d+ ppt_us=\d+)\)', response)
        if timing:
          detail = ' ' + timing[1]
      raise RuntimeError(f'Chestnut power watchdog stopped worker ({reason}){detail}')
    if status == 78:
      raise RuntimeError('Chestnut power watchdog stopped worker')

  def _send(self, request):
    try:
      self.connection.send(request)
    except ConnectionError:
      # The worker may have exited in the idle interval between frames.
      self._check_watchdog_exit()
      raise

  def receive(self, timeout, *, reset_ack=False):
    try:
      ok, result = self.responses.get(timeout=timeout)
    except queue.Empty:
      raise TimeoutError('sunnypilot model response timed out') from None
    if not ok:
      if str(result).startswith(('sunnypilot worker response failed:', 'Chestnut interlock:')):
        self._check_watchdog_exit(result)
      raise RuntimeError(result)
    if reset_ack:
      if result is not None:
        raise RuntimeError('Unexpected reset acknowledgement')
    elif self.output_slot is not None:
      return self.output_slot.receive(result)
    return result

  def reset(self):
    if self.drain_deadline is not None:
      self.receive(max(0., self.drain_deadline - time.monotonic()))
      self.drain_deadline = None
    self._send('reset')
    self.receive(2, reset_ack=True)
    if self.sampled_camera or self.key in op10.MODELS:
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
      # The non-packed worker may require the original slot spacing even
      # when its sampler/warp reads only the aligned Y and UV planes.
      count = self.copy_bytes or self.size
      for i, key in enumerate(self.vision_input_names):
        buf = bufs[key]
        if (buf.width, buf.height) != self.dims or buf.stride != self.stride or buf.uv_offset != self.uv_offset:
          raise ValueError('Unexpected NV12 camera layout')
        data = np.frombuffer(buf.data, np.uint8, count=count)
        np.frombuffer(self.shared, np.uint8, count, self.frame_offset + i * self.size)[:] = data
      self._send((transforms, inputs))
      try:
        if started is None:
          result = self.receive(INFERENCE_TIMEOUT)
        else:
          # Full-frame NV12 upload and AMD warp share one model interval,
          # including IPC and readback. There is no grace frame for Springbok.
          deadline = started + FRAME_SECONDS
          result = self.receive(max(0., deadline - time.monotonic()))
          if time.monotonic() >= deadline:
            raise TimeoutError('Springbok frame exceeded one model interval')
      except TimeoutError:
        if not self.startup_grace_available:
          raise
        self.startup_grace_available = False
        self.drain_deadline = time.monotonic() + STARTUP_DRAIN_TIMEOUT
        log_event('sunny_startup_frame_late', model=self.key)
        return None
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
    if self.output_slot is not None:
      self.output_slot.close()
      self.output_slot = None
    if self.shared is not None:
      self.shared.close()
      self.shared = None
