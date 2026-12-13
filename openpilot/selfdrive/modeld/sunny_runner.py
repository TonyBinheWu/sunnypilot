"""An isolated, version-pinned runtime with two shared camera buffers and one in-flight request."""
from contextlib import nullcontext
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

from openpilot.common import sunny_models as catalog
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

INFERENCE_TIMEOUT = .15  # unchanged for the local QCOM process
EXTERNAL_TIMEOUT = .035


def read_responses(connection, responses, stamp_pairs=False):
  # Connection.poll() signals the first bytes of a packet. A partial pickle
  # must not leave the driving loop blocked in recv() past its deadline.
  try:
    while True:
      ok, value = connection.recv()
      if stamp_pairs and ok and type(value) is tuple and len(value) == 2:
        # The parent timestamps complete replies. Never trust a worker clock
        # or infer completion from a readable socket header.
        value = (*value, time.monotonic_ns())
      responses.put((ok, value))
      if not ok:
        return
  except Exception as exc:
    responses.put((False, f'sunnypilot worker response failed: {exc!r}'))


class Sender:
  """Keep a partial socket write out of the selector's deadline path."""
  def __init__(self, model):
    self.requests = queue.Queue(maxsize=1)
    self.stopping = False
    self.worker = threading.Thread(target=self._write, args=(model.connection, model.responses), daemon=True, name='sunny-tx')
    self.worker.start()

  def _write(self, connection, responses):
    while (request := self.requests.get()) is not None:
      if self.stopping:
        return
      try:
        connection.send(request)
        if self.stopping:
          return
      except Exception:
        responses.put((False, 'sunnypilot model dispatch failed'))
        return

  def close(self):
    self.stopping = True
    try:
      self.requests.put_nowait(None)
    except queue.Full:
      # Finish the one outstanding write and exit without waiting for another request.
      pass


class SunnyModelState:
  sender = None
  clock = staticmethod(time.monotonic)
  signal_shadow = None
  held_output = False
  vision_input_names = ('img', 'big_img')

  def __init__(self, width, height, key, *, export_images=False, share_from=None):
    entry = catalog.catalog()[key]
    self.usbgpu = entry['big']
    # The selector remembers the chosen label. The worker and modelV2 report the model actually loaded.
    self.key = entry.get('source_key', key)
    self.process = self.shared = self.connection = None
    self.stride, y_height, _, self.size = get_nv12_info(width, height)
    self.dims, self.uv_offset = (width, height), self.stride * y_height
    self.image_file = None
    self.image_owner = share_from
    if share_from is not None and (self.usbgpu or not share_from.usbgpu or share_from.image_file is None or
                                   self.dims != share_from.dims or self.size != share_from.size):
      raise ValueError('invalid shared camera source')
    try:
      if export_images:
        self.image_file = tempfile.TemporaryFile()
      images = self.image_file if share_from is None else share_from.image_file
      with nullcontext(images) if images is not None else tempfile.TemporaryFile() as f:
        if share_from is None:
          f.truncate(self.size * 2)
        self.shared = mmap.mmap(f.fileno(), self.size * 2)
        a, b = socket.socketpair()
        with a, b:
          self.connection = Connection(a.detach())
          self.process = subprocess.Popen([sys.executable, '-m', 'openpilot.selfdrive.modeld.sunny_worker', self.key,
                                           str(width), str(height), str(b.fileno()), str(f.fileno()), str(os.getpid()),
                                           *(['--packed'] if self.key == catalog.ETCW and not export_images else [])],
                                          pass_fds=(b.fileno(), f.fileno()))
        self.responses = queue.SimpleQueue()
        threading.Thread(target=read_responses, args=(self.connection, self.responses, export_images), daemon=True).start()
        self._accept_layout(self.receive(105))
        # The paired replay owns its two senders. A standalone USB worker
        # also needs bounded dispatch if its peer stops draining the socket.
        if self.usbgpu and not export_images:
          self.sender = Sender(self)
    except BaseException:
      self.close()
      raise

  def _accept_layout(self, ready):
    # Old workers report just the navigation inputs and need the full slot.
    views, count = (ready, self.size) if isinstance(ready, list) else (ready['views'], ready['camera_bytes'])
    stride, rows, uv_rows, size = get_nv12_info(*self.dims)
    if size != self.size or type(count) is not int or count not in (size, stride * (rows + uv_rows)):
      raise ValueError('unexpected worker frame length')
    self.packed_offset = None if isinstance(ready, list) else ready.get('packed_offset')
    offset = self.packed_offset
    if offset is not None and (type(offset) is not int or not 0 <= offset <= 65536 or offset + 2 * count > 2 * size or
                               not self.usbgpu or self.key != catalog.ETCW or self.image_file is not None or self.image_owner is not None):
      raise ValueError('invalid direct ETCW mapping')
    self.views = dict.fromkeys(views)
    # The local worker stages one pair on behalf of both readers.
    self.copy_size = max(count, self.image_owner.copy_size) if self.image_owner is not None else count

  def receive(self, timeout):
    try:
      ok, result = self.responses.get(timeout=timeout)
    except queue.Empty:
      raise TimeoutError('sunnypilot model response timed out') from None
    if not ok:
      raise RuntimeError(result)
    return result

  def reset(self):
    self.connection.send('reset')
    self.receive(2)

  def stage(self, bufs):
    count = getattr(self, 'copy_size', self.size)
    for i, key in enumerate(self.vision_input_names):
      buf = bufs[key]
      if (buf.width, buf.height) != self.dims or buf.stride != self.stride or buf.uv_offset != self.uv_offset:
        raise ValueError('Unexpected NV12 camera layout')
      data = np.frombuffer(buf.data, np.uint8, count=self.size)
      offset = getattr(self, 'packed_offset', None)
      start = i * self.size if offset is None else offset + i * count
      np.frombuffer(self.shared, np.uint8, count, start)[:] = data[:count]

  def run(self, bufs, transforms, inputs, prepare_only):
    try:
      deadline = self.clock() + EXTERNAL_TIMEOUT if self.usbgpu else None
      self.stage(bufs)
      if self.sender is None:
        self.connection.send((transforms, inputs))
      else:
        self.sender.requests.put_nowait((transforms, inputs))
      result = self.receive(INFERENCE_TIMEOUT if deadline is None else max(0., deadline - self.clock()))
      if deadline is not None and self.clock() > deadline:
        raise TimeoutError('sunnypilot model response timed out')
      return None if prepare_only else result
    except BaseException:
      self.close()
      raise

  def close(self):
    if self.sender is not None:
      self.sender.close()
      self.sender = None
    if getattr(self, 'image_file', None) is not None:
      self.image_file.close()
      self.image_file = None
    self.image_owner = None
    if self.process is not None:
      self.process.kill()
      # The worker holds its process-wide GPU lock until actual exit. Reap
      # off the publication thread even when a USB syscall is stuck.
      threading.Thread(target=self.process.wait, name='sunny-reap', daemon=True).start()
      self.process = None
    if self.connection is not None:
      self.connection.close()
      self.connection = None
    if self.shared is not None:
      self.shared.close()
      self.shared = None
