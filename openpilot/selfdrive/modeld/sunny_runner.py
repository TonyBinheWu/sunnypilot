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


class SpringbokCameraWarp:
  """Use the already warmed CD210 camera kernel, never its policy or history."""
  def __init__(self, warp, size):
    from tinygrad import Tensor
    self.warp, self.size = warp, size
    self.blobs, self.calls = {}, {}
    self.output = None
    self.lookup = None
    self.started = None
    self.matrices = {k: np.zeros((3, 3), np.float32) for k in ('tfm', 'big_tfm')}
    self.args = {k: Tensor(v, device='NPY').realize() for k, v in self.matrices.items()}

  def _bind(self, bufs, transforms):
    from tinygrad import Tensor
    from openpilot.selfdrive.modeld.openpilot10 import bind_static
    frames = {}
    for name, arg, matrix in (('img', 'frame', 'tfm'), ('big_img', 'big_frame', 'big_tfm')):
      data = np.frombuffer(bufs[name].data, np.uint8)
      if data.size != self.size or not np.isfinite(transforms[name]).all():
        raise ValueError('Invalid Springbok camera input')
      key = (name, data.ctypes.data)
      if key not in self.blobs:
        if len(self.blobs) >= 64:
          self.calls.clear()
          self.blobs.clear()
        self.blobs[key] = Tensor.from_blob(data.ctypes.data, (self.size,), dtype='uint8', device='QCOM')
      frames[arg] = self.blobs[key]
      self.matrices[matrix][:] = transforms[name]
    pair = tuple(frames.values())
    if pair not in self.calls:
      if len(self.calls) >= 64:
        self.calls.clear()
      self.calls[pair] = bind_static(self.warp, **self.args, **frames)
    return self.calls[pair]

  def prepare_ring(self, bufs, transforms, count):
    # VisionIPC maps each slot lazily. Register only buffers received as a
    # synchronized pair, before priming the policy. Never wait for a lost slot.
    if self.started is None:
      self.started = time.monotonic()
    self._bind(bufs, transforms)
    if len(self.blobs) < count and time.monotonic() - self.started < 1.:
      return False
    self._prepare_lookup(bufs, transforms)
    return True

  @staticmethod
  def _signature(transforms):
    return tuple(np.asarray(transforms[name], dtype=np.float32).reshape(3, 3).tobytes() for name in ('img', 'big_img'))

  def _prepare_lookup(self, bufs, transforms):
    # CD210 is a nearest-neighbour gather. Ask that exact kernel which
    # source byte it reads, including lens, UV layout, rounding and clipping.
    from tinygrad import Tensor
    if 2 * self.size > 1 << 24:
      return
    addresses = np.arange(2 * self.size, dtype=np.uint32).reshape(2, self.size)
    offsets = np.zeros((2, 196608), np.intp)
    for shift in (0, 8, 16):
      pair = {name: Tensor((addresses[i] >> shift).astype(np.uint8), device='QCOM').realize()
              for i, name in enumerate(('frame', 'big_frame'))}
      encoded = self.warp(**self.args, **pair).numpy()
      if encoded.shape != (2, 6, 128, 256) or encoded.dtype != np.uint8:
        raise ValueError('Invalid Springbok lookup output')
      offsets |= encoded.reshape(offsets.shape).astype(np.intp) << shift
    offsets[1] -= self.size
    if offsets.min() < 0 or offsets.max() >= self.size:
      raise ValueError('Invalid Springbok lookup bounds')
    # Compare every byte on the same discarded live pair. Only cache
    # addresses, never pixels. Avoid slower CPU mappings on some devices.
    expected = self._bind(bufs, transforms)().numpy().reshape(offsets.shape)
    actual = np.empty_like(expected)
    start = time.monotonic()
    self._gather(bufs, offsets, actual)
    if time.monotonic() - start < .003 and np.array_equal(expected, actual):
      self.lookup = self._signature(transforms), offsets, np.empty_like(actual)

  def _gather(self, bufs, offsets, output):
    for i, name in enumerate(('img', 'big_img')):
      data = np.frombuffer(bufs[name].data, np.uint8)
      if data.size != self.size:
        raise ValueError('Invalid Springbok camera size')
      np.take(data, offsets[i], out=output[i], mode='clip')

  def __call__(self, bufs, transforms, shared):
    from tinygrad import dtypes
    if self.lookup is not None and self.lookup[0] == self._signature(transforms):
      output = self.lookup[2]
      self._gather(bufs, self.lookup[1], output)
      shared[op10.HOST_HEADER:op10.HOST_HEADER + output.nbytes] = memoryview(output).cast('B')
      return
    image = self._bind(bufs, transforms)()
    if self.output is None or self.output[0] is not image:
      if image.shape != (2, 6, 128, 256) or image.dtype != dtypes.uint8:
        raise ValueError('Invalid Springbok camera output')
      self.output = image, image._buffer()
    # copyout fences the QCOM submission before releasing the VisionIPC pair.
    with memoryview(shared)[op10.HOST_HEADER:op10.HOST_HEADER + 393216] as output:
      self.output[1].copyout(output)


class SunnyModelState:
  frame_offset = 0
  springbok = False
  completed_frames = 0
  camera_warp = None
  compact_parser = None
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

  def configure_camera_warp(self, standby):
    if (self.springbok and self.dims == (1344, 760) and getattr(standby, 'key', None) == 'cd210'
        and standby.WARP_DEV == 'QCOM' and not standby.usbgpu):
      self.camera_warp = SpringbokCameraWarp(standby.warp, get_nv12_info(*self.dims)[3])
      if not os.getenv('SEND_RAW_PRED'):
        from openpilot.selfdrive.modeld.parse_model_outputs import Parser
        self.compact_parser = Parser()

  def prime_after_standby(self, bufs, transforms, ring_size=0):
    """Refresh idle queues. The discarded camera probe never enters the policy."""
    if not self.prime_pending:
      return False
    try:
      if self.camera_warp is not None:
        if ring_size and not self.camera_warp.prepare_ring(bufs, transforms, ring_size):
          return True
        if self.compact_parser is not None:
          from openpilot.selfdrive.modeld.openpilot10 import HEADS, unpack_heads
          unpack_heads(self.compact_parser, bytes(4 * sum(HEADS.values())))
        self.camera_warp(bufs, transforms, bytearray(op10.HOST_HEADER + 393216))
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
        if self.camera_warp is None:
          data = np.frombuffer(buf.data, np.uint8, count=self.size)
          np.frombuffer(self.shared, np.uint8, self.size, self.frame_offset + i * self.size)[:] = data
      if self.camera_warp is not None:
        self.camera_warp(bufs, transforms, self.shared)
        inputs = dict(inputs, springbok_packed=True)
        if self.compact_parser is not None:
          inputs['springbok_heads'] = True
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
          received = time.monotonic()
          if self.compact_parser is not None:
            from openpilot.selfdrive.modeld.openpilot10 import unpack_heads
            result = unpack_heads(self.compact_parser, result)
          finished = time.monotonic() if self.compact_parser is not None else received
          if finished > deadline:
            raise TimeoutError(f'Springbok frame exceeded 35 ms after {self.completed_frames} frames, '
                               f'copy and dispatch {(0.035-remaining)*1000:.2f} ms, reply {(received-started)*1000:.2f} ms, total {(finished-started)*1000:.2f} ms')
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
    if self.process is not None and self.springbok:
      # The worker can be gone before its error reaches the connection.
      # Do not wait on persistent storage in the fallback path.
      try:
        from openpilot.selfdrive.modeld.egpu_power_guard import save_trip_record
        threading.Thread(target=save_trip_record, daemon=True).start()
      except Exception:
        pass
    if self.process is not None:
      self.process.kill()
      try:
        self.process.wait(timeout=.1)
      except subprocess.TimeoutExpired:
        threading.Thread(target=self.process.wait, daemon=True).start()
      self.process = None
    if self.connection is not None:
      self.connection.close()
      self.connection = None
    if self.shared is not None:
      self.shared.close()
      self.shared = None
