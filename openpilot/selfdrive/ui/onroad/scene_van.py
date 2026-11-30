"""Display-only body classification from the current camera's car and truck crops."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
import hashlib
import logging
import math
from pathlib import Path
import time

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / 'models/van/body_type.onnx'
MODEL_HASH = '413bd15134e6379b32f084783fd8afd37cddbe388f509ad441b4346f2f5b3967'
LITE_MODEL = MODEL.with_suffix('.tflite')
LITE_HASH = 'bbbb34dabf2dbeeb0b3bbd3da71766ccee6d419ebf8e2abf231c82e4bdec5126'
THRESHOLD = .60
STRICT_THRESHOLD = .90
MAX_WAIT = .085
MAX_CROPS = 3


@dataclass(frozen=True)
class CameraPixels:
  frame: int
  eof: int
  width: int
  height: int
  stride: int
  uv_offset: int
  data: bytes

  @classmethod
  def capture(cls, buf, frame, eof):
    width, height, stride, uv = buf.width, buf.height, buf.stride, buf.uv_offset
    if not (0 < width <= 2048 and 0 < height <= 1280 and width % 2 == height % 2 == stride % 2 == 0
            and width <= stride <= 4096 and height * stride <= uv and buf.frame_id == frame):
      return None
    end = uv + height // 2 * stride
    view = buf.data
    if not 0 < end <= min(len(view), 5 * 1024 * 1024):
      return None
    # VisionIPC buffers belong to camerad. Its producer can recycle a ring slot.
    data = bytes(view[:end])
    return cls(frame, eof, width, height, stride, uv, data) if buf.frame_id == frame else None

  def crop(self, bounds):
    import cv2
    x0, y0, x1, y1 = (v - v % 2 for v in bounds)
    y = np.frombuffer(self.data, np.uint8, self.height * self.stride).reshape(self.height, self.stride)[y0:y1, x0:x1]
    uv = np.frombuffer(self.data, np.uint8, self.height // 2 * self.stride, self.uv_offset).reshape(self.height // 2, self.stride // 2, 2)
    chroma = uv[y0//2:y1//2, x0//2:x1//2]
    interpolation = cv2.INTER_AREA if min(y.shape) > 160 else cv2.INTER_LINEAR
    return cv2.cvtColorTwoPlane(cv2.resize(y, (160, 160), interpolation=interpolation),
                                cv2.resize(chroma, (80, 80), interpolation=interpolation), cv2.COLOR_YUV2BGR_NV12)


def candidates(shape, detections):
  height, width = shape[:2]
  ranked = []
  for index, (kind, box) in enumerate(detections):
    if kind not in ('car', 'truck', 'bus'):
      continue
    x, y, w, h = box
    if not all(map(math.isfinite, box)):
      continue
    # A body crossing the horizontal image edge can still have a clear visible
    # silhouette. Use only observed pixels and apply the stricter score below.
    left, right = max(0., x), min(1., x+w)
    if not (1 <= y*height < (y+h)*height <= height-1 and (right-left)*width >= 48 and h*height >= 24
            and right-left >= .90*w):
      continue
    # Adjacent silhouettes often overlap at the corners. Reject a crop when a
    # single neighbour covers nearly half the body, or substantially covers its center.
    for j, (_, (xx, yy, ww, hh)) in enumerate(detections):
      overlap = max(0., min(x+w, xx+ww) - max(x, xx)) * max(0., min(y+h, yy+hh) - max(y, yy))
      center_covered = xx <= x + w/2 <= xx + ww and yy <= y + h/2 <= yy + hh
      if j != index and overlap > (.30 if center_covered else .45)*w*h:
        break
    else:
      bounds = int(left*width), int(y*height), int(right*width), int((y+h)*height)
      ranked.append((-w*h, index, bounds))
  return sorted(ranked)


def tensor(bgr):
  import cv2
  patch = cv2.resize(bgr, (160, 160), interpolation=cv2.INTER_AREA if min(bgr.shape[:2]) > 160 else cv2.INTER_LINEAR)
  return np.ascontiguousarray(patch[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.


def is_van(base_kind, score, box=None):
  at_edge = box is not None and (box[0] <= .002 or box[0] + box[2] >= .998)
  return score >= (STRICT_THRESHOLD if base_kind == 'bus' or at_edge else THRESHOLD)


class VanClassifier:
  def __init__(self):
    self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='van-body')
    self.pending = self.session = self.interpreter = None
    self.disabled = False
    self.next_index = {}

  def load(self):
    try:
      from ai_edge_litert.interpreter import Interpreter
    except ImportError:
      import onnxruntime as ort
      data = MODEL.read_bytes()
      if hashlib.sha256(data).hexdigest() != MODEL_HASH:
        raise ValueError('Van body model digest mismatch')
      opts = ort.SessionOptions()
      opts.intra_op_num_threads = 2
      opts.inter_op_num_threads = 1
      opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
      opts.add_session_config_entry('session.inter_op.allow_spinning', '0')
      self.session = ort.InferenceSession(data, opts, providers=['CPUExecutionProvider'])
    else:
      data = LITE_MODEL.read_bytes()
      if hashlib.sha256(data).hexdigest() != LITE_HASH:
        raise ValueError('Van body LiteRT model digest mismatch')
      self.interpreter = Interpreter(model_content=data, num_threads=2)
      self.interpreter.allocate_tensors()
      self.input_index = self.interpreter.get_input_details()[0]['index']
      self.output_index = self.interpreter.get_output_details()[0]['index']

  def score(self, bgr):
    if self.session is None and self.interpreter is None:
      self.load()
    rgb = tensor(bgr)
    if self.interpreter is None:
      probabilities = self.session.run(['body_type'], {'rgb': rgb})[0]
    else:
      self.interpreter.set_tensor(self.input_index, np.ascontiguousarray(rgb.transpose(0, 2, 3, 1)))
      self.interpreter.invoke()
      probabilities = self.interpreter.get_tensor(self.output_index)
    if probabilities.shape != (1, 4) or not np.isfinite(probabilities).all():
      raise ValueError('Invalid van body classifier output')
    return float(probabilities[0, 3])

  def refine(self, frame, detections, unscored=None):
    now = time.monotonic()
    deadline = min(now + MAX_WAIT, frame.stamp + .60)
    if self.disabled or not frame.stamp <= now < deadline or (self.pending and not self.pending.done()):
      return detections
    pixels = frame.source
    if pixels is None or (pixels.frame, pixels.eof) != (frame.frame, frame.boot_eof):
      return detections
    ranked = candidates((pixels.height, pixels.width), detections)
    if not ranked:
      return detections
    # Rotate fairly when the frame has more candidates than can fit in its
    # shared time budget. Never queue behind a crop that has already timed out.
    pos = self.next_index.get(frame.name, 0) % len(ranked)
    remaining = {i for _, i, _ in ranked}
    refined = detections
    for _ in range(min(len(ranked), MAX_CROPS)):
      if time.monotonic() >= deadline:
        break
      _, index, bounds = ranked[pos]
      pos = (pos + 1) % len(ranked)
      self.next_index[frame.name] = pos
      self.pending = self.pool.submit(self._score_once, pixels, bounds)
      try:
        score = self.pending.result(timeout=max(0., deadline - time.monotonic()))
      except TimeoutError:
        break
      if self.disabled or time.monotonic() > deadline:
        break
      remaining.discard(index)
      if is_van(detections[index][0], score, detections[index][1]):
        if refined is detections:
          refined = list(detections)
        refined[index] = ('van', detections[index][1])
    if self.disabled or time.monotonic() > frame.stamp + .60:
      return detections
    if unscored is not None:
      unscored.update(remaining)
    return refined

  def _score_once(self, pixels, bounds):
    try:
      return self.score(pixels.crop(bounds))
    except Exception:
      logging.getLogger(__name__).exception('Van body classification disabled')
      self.disabled = True
      return 0.
