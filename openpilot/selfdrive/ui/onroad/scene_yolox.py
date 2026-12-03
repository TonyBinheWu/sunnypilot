"""Front-camera YOLOX inference with a common BGR input and source-camera box decoder."""
import hashlib
from pathlib import Path

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / "models/yolox/yolox_nano.onnx"
MODEL_SHA256 = "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d"
INPUT = 416
QUALITY_INPUT = 640
CPU_THRESHOLD = .25
GPU_THRESHOLD = .35
QUALITY_MODEL = MODEL.with_name("yolox_s.onnx")
QUALITY_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
NAMES = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
VEHICLES = frozenset((2, 5, 7))


def decode(output, grids, strides, threshold=.5):
  predictions = output[0]
  if predictions.shape != (len(grids), 85):
    raise ValueError("unexpected YOLOX output")
  labels = predictions[:, 5:].argmax(axis=1)
  scores = predictions[:, 4] * predictions[np.arange(len(labels)), 5 + labels]
  return decode_candidates(predictions[:, :4], scores, labels, grids, strides, threshold)


def decode_candidates(boxes, scores, labels, grids, strides, threshold):
  indices = np.flatnonzero((scores >= threshold) & (scores <= 1) & np.isin(labels, list(NAMES)))
  indices = indices[np.argsort(-scores[indices], kind="stable")]
  centers = (boxes[indices, :2] + grids[indices]) * strides[indices]
  sizes = np.exp(np.clip(boxes[indices, 2:4], -12, 8)) * strides[indices]
  mins, maxs = centers - sizes / 2, centers + sizes / 2
  keep, result = [], []
  for i, index in enumerate(indices):
    if not np.isfinite(mins[i]).all() or not np.isfinite(maxs[i]).all():
      continue
    kind = labels[index]
    related = [k for k in keep if labels[indices[k]] == kind or kind in VEHICLES and labels[indices[k]] in VEHICLES]
    if related:
      overlap = np.maximum(0, np.minimum(maxs[i], maxs[related]) - np.maximum(mins[i], mins[related])).prod(axis=1)
      union = sizes[i].prod() + sizes[related].prod(axis=1) - overlap
      # The same vehicle body can receive competing COCO classes. Only merge
      # almost identical outlines; overlapping a bus and a smaller car is common.
      same = labels[indices[related]] == kind
      if np.any((same & (overlap > .45 * union)) | (~same & (overlap >= .82 * union))):
        continue
    keep.append(i)
    result.append({"kind": NAMES[labels[index]], "score": float(scores[index]),
                   "box": [float(v) for v in (*mins[i], *maxs[i])]})
    if len(result) == 24:
      break
  return result


def output_grid(input_size=INPUT):
  grids, strides = [], []
  for stride in (8, 16, 32):
    side = input_size // stride
    grids.append(np.indices((side, side))[::-1].reshape(2, -1).T)
    strides.append(np.full((side * side, 1), stride))
  return np.concatenate(grids), np.concatenate(strides)


def padded_input(bgr, input_size=INPUT):
  # Match YOLOX ValTransform: top-left BGR, uint8 interpolation, gray 114 padding.
  import cv2
  height, width = bgr.shape[:2]
  scale = input_size / max(width, height)
  w, h = max(1, int(width * scale)), max(1, int(height * scale))
  image = np.full((input_size, input_size, 3), 114, np.uint8)
  image[:h, :w] = cv2.resize(bgr, (w, h), interpolation=cv2.INTER_LINEAR)
  return image, (w, h)


def source_boxes(detections, viewport):
  width, height = viewport
  result = []
  for det in detections:
    x1, y1, x2, y2 = det["box"]
    if x1 < min(width, x2) and y1 < min(height, y2) and x2 > 0 and y2 > 0:
      result.append((det["kind"], (x1 / width, y1 / height, (x2 - x1) / width, (y2 - y1) / height)))
  return result


def box_overlap(a, b):
  """Return IoU and the fraction of a covered by b (detector pixel coordinates)."""
  area = (a[2] - a[0]) * (a[3] - a[1])
  overlap = max(0., min(a[2], b[2]) - max(a[0], b[0])) * max(0., min(a[3], b[3]) - max(a[1], b[1]))
  union = area + (b[2] - b[0]) * (b[3] - b[1]) - overlap
  return (overlap / union, overlap / area) if area > 0 and union > 0 else (0., 0.)


def model_spec(side):
  return {INPUT: (MODEL, MODEL_SHA256), QUALITY_INPUT: (QUALITY_MODEL, QUALITY_SHA256)}[side]


def verified_model(side=INPUT):
  path, digest = model_spec(side)
  data = path.read_bytes()
  if hashlib.sha256(data).hexdigest() != digest:
    raise ValueError(f"YOLOX weights failed integrity check: {path.name}")
  return data


class YoloDetector:
  def __init__(self, threshold=CPU_THRESHOLD, side=INPUT):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 3
    options.inter_op_num_threads = 1
    for group in ("intra", "inter"):
      options.add_session_config_entry(f"session.{group}_op.allow_spinning", "0")
    self.session = ort.InferenceSession(verified_model(side), options, providers=["CPUExecutionProvider"])
    self.grid, self.strides = output_grid(side)
    self.threshold = threshold
    self.side = side
    self.confirmed = {}

  def infer(self, image, threshold=None):
    batch = np.ascontiguousarray(image.transpose(2, 0, 1)[None], dtype=np.float32)
    out, = self.session.run(None, {"images": batch})
    return decode(out, self.grid, self.strides, self.threshold if threshold is None else threshold)

  def detect_frame(self, frame):
    image, viewport = padded_input(frame.image, self.side)
    boxes = self.infer(image, min(.15, self.threshold))
    return self.confirm_frame(frame, boxes, viewport, self.threshold)

  def confirm_frame(self, frame, boxes, viewport, threshold):
    # A weak current box can bridge a brief contrast loss only after a strong
    # observation from this same camera. Never carry a box across an empty frame.
    stamp = frame.boot_eof
    geometry = (frame.size, viewport, threshold)
    last, previous_geometry, anchors = self.confirmed.get(frame.name, (0, None, []))
    if previous_geometry != geometry or not 0 < stamp - last <= 650_000_000:
      anchors = []
    anchors = [(box, t) for box, t in anchors if stamp - t <= 650_000_000]
    confirmed, visible = [], []
    for box in boxes:  # NMS returns highest confidence first.
      strong = box['score'] >= threshold
      # A small tail lamp or body fragment inside a detected vehicle must not become another car.
      if not strong and any(other['kind'] == box['kind'] and box_overlap(box['box'], other['box'])[1] >= .8 for other in visible):
        continue
      matches = [i for i, (old, _) in enumerate(anchors)
                 if old['kind'] == box['kind'] and box_overlap(old['box'], box['box'])[0] >= .5]
      if strong or len(matches) == 1:
        confirmed.append((box, stamp if strong else anchors[matches[0]][1]))
        visible.append(box)
      for i in reversed(matches):
        anchors.pop(i)
    self.confirmed[frame.name] = (stamp, geometry, confirmed)
    return source_boxes(visible, viewport)

  def detect(self, bgr):
    image, viewport = padded_input(bgr, self.side)
    return source_boxes(self.infer(image), viewport)
