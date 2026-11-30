"""Optional display-only body type for well-resolved EfficientDet car and truck crops."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from dataclasses import dataclass
import hashlib
import logging
from pathlib import Path
import time

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / 'models/van/body_type.onnx'
MODEL_HASH = '0f32c23c7388f49294c565a3933de42c5c7910041bd73931f9352381d1525978'
THRESHOLD = .90
MAX_WAIT = .085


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
    if kind not in ('car', 'truck'):
      continue
    x, y, w, h = box
    if not (.01 <= x < x+w <= .99 and .01 <= y < y+h <= .99 and w*width >= 48 and h*height >= 24):
      continue
    # Another object's box covering this body makes its subtype ambiguous.
    for j, (_, (xx, yy, ww, hh)) in enumerate(detections):
      overlap = max(0., min(x+w, xx+ww) - max(x, xx)) * max(0., min(y+h, yy+hh) - max(y, yy))
      if j != index and overlap > .25*w*h:
        break
    else:
      bounds = int(x*width), int(y*height), int((x+w)*width), int((y+h)*height)
      ranked.append((-w*h, index, bounds))
  return sorted(ranked)


def tensor(bgr):
  import cv2
  patch = cv2.resize(bgr, (160, 160), interpolation=cv2.INTER_AREA if min(bgr.shape[:2]) > 160 else cv2.INTER_LINEAR)
  return np.ascontiguousarray(patch[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255.


class VanClassifier:
  def __init__(self):
    self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='van-body')
    self.pending = self.session = None
    self.disabled = False
    self.next_index = {}

  def score(self, bgr):
    if self.session is None:
      import onnxruntime as ort
      data = MODEL.read_bytes()
      if hashlib.sha256(data).hexdigest() != MODEL_HASH:
        raise ValueError('Van body model digest mismatch')
      opts = ort.SessionOptions()
      opts.intra_op_num_threads = opts.inter_op_num_threads = 1
      opts.add_session_config_entry('session.intra_op.allow_spinning', '0')
      opts.add_session_config_entry('session.inter_op.allow_spinning', '0')
      self.session = ort.InferenceSession(data, opts, providers=['CPUExecutionProvider'])
    probabilities = self.session.run(['body_type'], {'rgb': tensor(bgr)})[0]
    if probabilities.shape != (1, 3) or not np.isfinite(probabilities).all():
      raise ValueError('Invalid van body classifier output')
    return float(probabilities[0, 2])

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
    # One crop per lens frame, rotating the admitted boxes to cover traffic queues.
    pos = self.next_index.get(frame.name, 0) % len(ranked)
    _, index, bounds = ranked[pos]
    self.next_index[frame.name] = pos + 1
    self.pending = self.pool.submit(self._score_once, pixels, bounds)
    try:
      score = self.pending.result(timeout=max(0., deadline - time.monotonic()))
    except TimeoutError:
      return detections
    if time.monotonic() > deadline or self.disabled:
      return detections
    if unscored is not None:
      unscored.update(i for _, i, _ in ranked if i != index)
    if score < THRESHOLD:
      return detections
    refined = list(detections)
    refined[index] = ('van', detections[index][1])
    return refined

  def _score_once(self, pixels, bounds):
    try:
      return self.score(pixels.crop(bounds))
    except Exception:
      logging.getLogger(__name__).exception('Van body classification disabled')
      self.disabled = True
      return 0.
