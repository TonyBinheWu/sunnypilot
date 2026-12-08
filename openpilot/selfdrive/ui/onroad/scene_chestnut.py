"""Optional, process-isolated perception inference on a Chestnut reserved for display."""
import ctypes
import hashlib
import logging
import math
import multiprocessing
import os
from pathlib import Path
import signal
import sys
import time

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_yolox import ROAD_THRESHOLD, ROAD_INPUT, decode_candidates, model_spec, output_grid, padded_input, source_boxes, verified_model

logger = logging.getLogger(__name__)
SHAPE = (ROAD_INPUT[1], ROAD_INPUT[0], 3)
FIRMWARE = Path(__file__).resolve().parents[3] / 'system/hardware/chestnut/gfx1200'
FW_BASE = 'https://gitlab.com/kernel-firmware/linux-firmware/-/raw/1e2c15348485939baf1b6d1f5a7a3b799d80703d/amdgpu/'
MAX_WAIT = .18
WARM_SAMPLES = 5


def warm_budget(samples):
  if (not isinstance(samples, (tuple, list)) or len(samples) != WARM_SAMPLES
      or not all(isinstance(n, (int, float)) and math.isfinite(n) and n > 0 for n in samples)):
    return None
  # One scheduling outlier does not reject a fast card. A bridge whose warm
  # p80 already exceeds the budget cannot keep both camera streams fresh.
  p80 = sorted(samples)[-2]
  if p80 >= MAX_WAIT:
    return None
  return min(MAX_WAIT, max(.025, 1.25 * p80 + .012))


def bridge_available():
  from openpilot.common import sunny_models
  from openpilot.system.hardware.usbgpu import get_usbgpu_device, is_current_usbgpu_firmware
  # This is the same immutable boot snapshot modeld uses, including recovery.
  # "auto" reserves the card for the driver even while a late bridge is enumerating.
  if not sunny_models.internal_primary(boot=True):
    return False
  bridge = get_usbgpu_device()
  return bool(bridge and bridge.speed_mbps >= 5000 and is_current_usbgpu_firmware(bridge.product))


class TinyYolo:
  def __init__(self, device, threshold, side=ROAD_INPUT):
    from tinygrad import Tensor, TinyJit, dtypes
    from tinygrad.helpers import Context
    from tinygrad.nn.onnx import OnnxRunner

    verified_model(side)
    # Resize/slice/reshape instructions are baked into these static ONNX exports.
    # Resolve their scalar arguments on the host, before transferring weights.
    with Context(DEV="CPU"):
      run = OnnxRunner(model_spec(side)[0])
      for node in run.graph_nodes:
        for i, key in enumerate(node.inputs):
          if key in run.graph_values:
            run._get_python_const(key, node.op, i)
    run.to(device)
    self.grid, self.strides = output_grid(side)
    self.device, self.threshold = device, threshold

    @TinyJit
    def short_output(image):
      batch = image.permute(2, 0, 1).unsqueeze(0).cast(dtypes.float32).contiguous()
      predictions, = run({"images": batch}).values()
      if predictions.shape != (1, len(self.grid), 85) or predictions.device != image.device:
        raise ValueError("YOLOX device or output mismatch")
      raw = predictions[0]
      classes = raw[:, 5:]
      score = classes.max(axis=1, keepdim=True) * raw[:, 4:5]
      label = classes.argmax(axis=1).cast(dtypes.float32).reshape(-1, 1)
      # Keep class selection and confidence on GPU: only six columns per anchor
      # cross the USB link, instead of all 85. The CPU performs sparse NMS.
      return Tensor.cat(raw[:, :4], score, label, dim=1).contiguous().realize()

    self.run = short_output

  def infer(self, image):
    from tinygrad import Tensor
    compact = self.run(Tensor(image, device=self.device).realize()).numpy()
    if compact.shape != (len(self.grid), 6) or not np.isfinite(compact).all():
      raise ValueError("invalid compact YOLOX GPU output")
    return decode_candidates(compact[:, :4], compact[:, 4], compact[:, 5], self.grid, self.strides, self.threshold)


def prepare_runtime(cache=None, target='USB+AMD:LLVM'):
  from openpilot.common.big_model_catalog import storage
  from openpilot.selfdrive.alpamayo.install import LLVM_FILE
  root = storage()
  cache = cache or root / 'scene-yolox'
  if 'tinygrad' in sys.modules:
    raise RuntimeError('Display GPU setup requires a fresh process')
  os.environ.update(DEV=target, GMMU="0", JIT_BATCH_SIZE="0", PARALLEL="0",
                    ALLOW_DEVICE_USAGE="1", XDG_CACHE_HOME=str(cache), CACHEDB=str(cache / "compiler.db"))
  # AGNOS provides LLVM; when present prefer the newer, verified gfx1200
  # toolchain installed alongside lat2v. Its z3 dependency lives in the same directory.
  compiler_dir = root / 'lat2v/runtime'
  if (compiler_dir / LLVM_FILE).is_file():
    if (compiler_dir / 'libz3.so.4').is_file():
      ctypes.CDLL(str(compiler_dir / 'libz3.so.4'), mode=ctypes.RTLD_GLOBAL)
    os.environ["LLVM_PATH"] = str(compiler_dir / LLVM_FILE)
  sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tinygrad_repo"))
  from tinygrad.runtime.autogen.am.fw import hashes
  # Populate only the checkout's matching tinygrad cache; its stock loader
  # independently checks every digest again before handing it to the card.
  directory = cache / 'tinygrad/downloads/fw'
  directory.mkdir(parents=True, exist_ok=True)
  firmware = sorted(FIRMWARE.glob('*.bin'))
  if len(firmware) != 8:
    raise RuntimeError('incomplete gfx1200 firmware bundle')
  for file in firmware:
    target = directory / hashlib.md5((FW_BASE + file.name).encode()).hexdigest()
    expected = hashes[file.name]
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
      continue
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
      raise ValueError(f'wrong gfx1200 firmware: {file.name}')
    temp = target.with_name(target.name + f'.{os.getpid()}.tmp')
    temp.write_bytes(data)
    temp.replace(target)


def worker(channel, shared, parent_pid, threshold):
  # Parent is the main sceneobjectd thread. Do not leave an orphan owning USB
  # after a manager stop, SIGKILL, or complete vehicle software restart.
  if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent_pid:
    return
  try:
    if not bridge_available():
      return
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    prepare_runtime()
    if not bridge_available():
      return
    claim_gpu_owner()
    from tinygrad import Device
    dev = Device["AMD"]
    if not dev.is_usb() or dev.arch != "gfx1200":
      raise RuntimeError("display inference requires USB AMD gfx1200")
    network = TinyYolo("AMD", min(.15, threshold))
    image = np.frombuffer(shared, dtype=np.uint8).reshape(SHAPE)
    for _ in range(3):  # compile, capture and run before accepting camera frames
      network.infer(image)
    warm = []
    for _ in range(WARM_SAMPLES):
      started = time.monotonic()
      network.infer(image)
      warm.append(time.monotonic() - started)
    channel.send(("ready", warm))
    while True:
      token = channel.recv()
      channel.send((token, network.infer(image)))
  except EOFError:
    pass
  except Exception:
    logger.exception("Chestnut display inference stopped")
  finally:
    channel.close()


class AutoDetector:
  def __init__(self, cpu):
    self.cpu = cpu
    self.last_backend = "cpu"
    self.process = self.channel = self.shared = None
    self.next_probe = self.started = 0.
    self.ready = False
    self.budget = 0.
    self.sequence = 0
    self.next_shared = 0.

  def stop(self):
    if self.channel is not None:
      self.channel.close()
    if self.process is not None and self.process.pid is not None:
      if self.process.is_alive():
        self.process.kill()
      self.process.join(0)
    self.channel = self.shared = None
    self.ready = False
    self.next_probe = time.monotonic() + 60.

  def probe(self, now, bgr):
    if now < self.next_probe:
      return
    self.next_probe = now + 5.
    if self.process is not None and self.channel is None:
      if self.process.pid is not None and self.process.is_alive():
        return  # e.g. Linux is still ending a USB wait; never create another owner
      self.process.close()
      self.process = None
    if not bridge_available():
      if self.process is not None:
        self.stop()
      return
    if self.process is None:
      ctx = multiprocessing.get_context("spawn")
      self.shared = ctx.RawArray("B", math.prod(SHAPE))
      # The first actual exposure is used only to warm and time this card.
      # It remains immutable until ready; CPU inference continues meanwhile.
      np.copyto(np.frombuffer(self.shared, dtype=np.uint8).reshape(SHAPE), padded_input(bgr, ROAD_INPUT)[0])
      self.channel, child = ctx.Pipe()
      self.process = ctx.Process(target=worker, args=(child, self.shared, os.getpid(), ROAD_THRESHOLD), daemon=True)
      try:
        self.process.start()
      finally:
        child.close()
      self.started = now

  def external(self, bgr, now, deadline, frame=None):
    self.probe(now, bgr)
    if self.channel is None:
      return None
    if not self.process.is_alive():
      self.stop()
      return None
    if not self.ready:
      if self.channel.poll(0):
        state, samples = self.channel.recv()
        self.budget = warm_budget(samples) if state == "ready" else None
        self.ready = self.budget is not None
        if not self.ready:
          logger.warning("Chestnut display worker did not meet the %.0f ms frame budget", 1000*MAX_WAIT)
          self.stop()
          return None
        logger.info("Chestnut display detector ready, measured response budget %.0f ms", self.budget*1000)
      elif now - self.started > 180:
        self.stop()
      else:
        return None
    if not self.ready:
      return None
    # Single in-flight frame. Never apply a delayed response to the next lens.
    if time.monotonic() + self.budget >= deadline:
      return None
    image, viewport = padded_input(bgr, ROAD_INPUT)
    self.sequence += 1
    np.copyto(np.frombuffer(self.shared, dtype=np.uint8).reshape(SHAPE), image)
    timeout = min(self.budget, deadline - time.monotonic())
    if timeout <= 0:
      return None
    sent = time.monotonic()
    self.channel.send(self.sequence)
    if self.channel.poll(max(0., min(sent + timeout, deadline) - time.monotonic())):
      token, boxes = self.channel.recv()
      received = time.monotonic()
      if token == self.sequence and received < deadline:
        self.budget = min(MAX_WAIT, max(self.budget, (received - sent)*1.25 + .012))
        if frame is not None:
          return self.cpu.confirm_frame(frame, boxes, viewport, ROAD_THRESHOLD)
        return source_boxes([box for box in boxes if box['score'] >= ROAD_THRESHOLD], viewport)
    self.stop()
    return None

  def detect_frame(self, frame):
    from openpilot.selfdrive.ui.onroad.scene_shared_gpu import request
    now = time.monotonic()
    if now >= self.next_shared:
      try:
        rows = request(frame, self.cpu)
        if rows is not None:
          self.last_backend = 'chestnut-shared'
          return rows
      except (OSError, ValueError):
        pass
      self.next_shared = now + .5
    return self.detect(frame.image, deadline=frame.stamp + .65, frame=frame)

  def detect(self, bgr, deadline=float('inf'), *, frame=None):
    self.last_backend = "cpu"
    try:
      result = self.external(bgr, time.monotonic(), deadline, frame)
    except (OSError, EOFError, RuntimeError, ValueError):
      logger.exception("Falling back to CPU display inference")
      self.stop()
      result = None
    if result is None:
      return self.cpu.detect_frame(frame) if frame is not None else self.cpu.detect(bgr)
    self.last_backend = "chestnut"
    return result
