"""Front-camera YOLOX inference with a common BGR input and source-camera box decoder."""
import hashlib
import time
from pathlib import Path

import numpy as np

MODEL = Path(__file__).resolve().parents[1] / "models/yolox/yolox_nano.onnx"
MODEL_SHA256 = "141e44b81fa421ce6715a34ea7d6f3b4045bf23397009bdad45a43e6da2e3b72"
INPUT = 416
ROAD_INPUT = (640, 384)  # width, height
QUALITY_INPUT = 640
CPU_THRESHOLD = .25
ROAD_THRESHOLD = .40
GPU_THRESHOLD = .35
QUALITY_MODEL = MODEL.with_name("yolox_s.onnx")
QUALITY_SHA256 = "c5c2d13e59ae883e6af3b45daea64af4833a4951c92d116ec270d9ddbe998063"
NAMES = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 9: "traffic light"}
DISPLAY_CLASS_COLUMNS = tuple(5 + label for label in NAMES)
VEHICLES = frozenset((2, 5, 7))


def decode(output, grids, strides, threshold=.5, *, include_signals=False):
  predictions = output[0]
  if predictions.shape != (len(grids), 85):
    raise ValueError("unexpected YOLOX output")
  # A displayed winner also wins among the display classes. Rule out rows
  # by that score before doing an 80-class argmax, which copies strided data.
  display_scores = predictions[:, DISPLAY_CLASS_COLUMNS[0]].copy()
  for column in DISPLAY_CLASS_COLUMNS[1:]:
    np.maximum(display_scores, predictions[:, column], out=display_scores)
  display_scores *= predictions[:, 4]
  rows = np.flatnonzero((display_scores >= threshold) & (display_scores <= 1))
  if not len(rows):
    return []
  if len(rows) < len(predictions):
    predictions, grids, strides = predictions[rows], grids[rows], strides[rows]
  labels = predictions[:, 5:].argmax(axis=1)
  scores = predictions[:, 4] * predictions[np.arange(len(labels)), 5 + labels]
  result = decode_candidates(predictions[:, :4], scores, labels, grids, strides, threshold)
  return result if include_signals else [d for d in result if d['kind'] != 'traffic light']


def decode_candidates(boxes, scores, labels, grids, strides, threshold):
  indices = np.flatnonzero((scores >= threshold) & (scores <= 1))
  if not len(indices):
    return []
  indices = indices[np.isin(labels[indices], list(NAMES))]
  indices = indices[np.argsort(-scores[indices], kind="stable")]
  centers = (boxes[indices, :2] + grids[indices]) * strides[indices]
  sizes = np.exp(np.clip(boxes[indices, 2:4], -12, 8)) * strides[indices]
  mins, maxs = centers - sizes / 2, centers + sizes / 2
  keep, result = [], []
  heads = 0
  for i, index in enumerate(indices):
    if not np.isfinite(mins[i]).all() or not np.isfinite(maxs[i]).all():
      continue
    kind = labels[index]
    if (kind == 9 and heads == 12) or (kind != 9 and len(result)-heads == 24):
      continue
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
    heads += int(kind == 9)
    result.append({"kind": NAMES[labels[index]], "score": float(scores[index]),
                   "box": [float(v) for v in (*mins[i], *maxs[i])]})
    if len(result) == 36:
      break
  return result


def output_grid(input_size=INPUT):
  width, height = (input_size, input_size) if isinstance(input_size, int) else input_size
  grids, strides = [], []
  for stride in (8, 16, 32):
    rows, cols = height // stride, width // stride
    grids.append(np.indices((rows, cols))[::-1].reshape(2, -1).T)
    strides.append(np.full((rows * cols, 1), stride))
  return np.concatenate(grids), np.concatenate(strides)


def _resize_into(bgr, dst):
  import cv2
  h, w, channels = dst.shape
  # OpenCV can write into a subrectangle with a larger row pitch, but
  # requires packed pixels. Preserve NumPy's cast/assignment for other views.
  packed = dst.strides[1:] == (channels * dst.itemsize, dst.itemsize) and dst.strides[0] >= w * dst.strides[1]
  result = cv2.resize(bgr, (w, h), dst=dst if packed else None, interpolation=cv2.INTER_LINEAR)
  if result is not dst:
    dst[:] = result


def padded_input(bgr, input_size=INPUT, *, out=None):
  # Match YOLOX ValTransform: top-left BGR, uint8 interpolation, gray 114 padding.
  height, width = bgr.shape[:2]
  dst_w, dst_h = (input_size, input_size) if isinstance(input_size, int) else input_size
  scale = min(dst_w / width, dst_h / height)
  w, h = max(1, int(width * scale)), max(1, int(height * scale))
  if out is None:
    image = np.empty((dst_h, dst_w, 3), np.uint8)
  else:
    if out.shape != (dst_h, dst_w, 3) or out.dtype != np.uint8:
      raise ValueError("unexpected YOLOX input buffer")
    image = out
  _resize_into(bgr, image[:h, :w])
  image[h:] = 114
  image[:h, w:] = 114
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


def add_detail_strip(image, viewport, bgr, *, overhead=False):
  """Use the Nano input's lower letterbox for a larger view around the road horizon."""
  width, height = viewport
  side = image.shape[0]
  top = height + (8 if overhead else 12)  # leave padding between independent views
  strip_height = side - top
  src_h, src_w = bgr.shape[:2]
  if width != side or strip_height < 72 or src_w <= side:
    return None
  crop_w = round(src_w * (.62 if overhead else .55))
  crop_h = round(crop_w * strip_height / side)
  left = (src_w - crop_w) // 2
  upper = min(src_h - crop_h, max(0, round(src_h * (.34 if overhead else .52)) - crop_h // 2))
  if not 0 < crop_h <= src_h:
    return None
  crop = bgr[upper:upper + crop_h, left:left + crop_w]
  _resize_into(crop, image[top:])
  return top, left * width / src_w, upper * height / src_h, crop_w / src_w, crop_h * height / (src_h * strip_height)


def merge_detail_strip(boxes, viewport, transform, *, overhead=False):
  top, offset_x, offset_y, scale_x, scale_y = transform
  width, height = viewport
  candidates = []
  for det in boxes:
    x1, y1, x2, y2 = det['box']
    if y1 < height and y2 < top:
      candidates.append((det, False))
    elif (det['kind'] in ('motorcycle', 'bicycle') or overhead and det['kind'] in ('traffic light', 'person')) and 1 < x1 < x2 < width-1 and top+1 < y1 < y2 < width-1:
      mapped = [offset_x + scale_x*x1, offset_y + scale_y*(y1-top),
                offset_x + scale_x*x2, offset_y + scale_y*(y2-top)]
      candidates.append(({**det, 'box': mapped}, True))

  # Resolve duplicates across views in original-image pixels. A tiny scooter
  # can be labelled as a car in the full view. Keep the stronger class only
  # when the boxes also agree on ground contact. Riders remain distinct.
  merged = []
  for det, detail in sorted(candidates, key=lambda pair: -pair[0]['score']):
    box = det['box']
    for kept, kept_detail in merged:
      if detail == kept_detail:
        continue
      other = kept['box']
      overlap = box_overlap(box, other)[0]
      if det['kind'] == kept['kind'] and overlap > .45:
        break
      if ({det['kind'], kept['kind']} <= {'car', 'truck', 'bus', 'bicycle', 'motorcycle'} and overlap > .5
          and abs(box[3] - other[3]) < .15 * min(box[3]-box[1], other[3]-other[1])):
        break
    else:
      merged.append((det, detail))
  return [det for det, _ in merged]


def model_spec(side):
  return {(256, 160): (MODEL, MODEL_SHA256), INPUT: (MODEL, MODEL_SHA256), ROAD_INPUT: (MODEL, MODEL_SHA256), QUALITY_INPUT: (QUALITY_MODEL, QUALITY_SHA256)}[side]


def verified_model(side=INPUT):
  path, digest = model_spec(side)
  data = path.read_bytes()
  if hashlib.sha256(data).hexdigest() != digest:
    raise ValueError(f"YOLOX weights failed integrity check: {path.name}")
  return data


class YoloDetector:
  last_backend = "cpu"

  def __init__(self, threshold=None, side=INPUT, *, adapt_to_budget=False):
    import onnxruntime as ort
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1 if adapt_to_budget else 3
    options.inter_op_num_threads = 1
    if adapt_to_budget:
      # The C4 can step down from 640x384 to 416x416. Release CPU workspaces
      # between runs instead of keeping allocations for both input shapes.
      options.enable_cpu_mem_arena = False
      options.enable_mem_pattern = False
    for group in ("intra", "inter"):
      options.add_session_config_entry(f"session.{group}_op.allow_spinning", "0")
    self.session = ort.InferenceSession(verified_model(side), options, providers=["CPUExecutionProvider"])
    self.grid, self.strides = output_grid(side)
    self.threshold = (ROAD_THRESHOLD if side == ROAD_INPUT else CPU_THRESHOLD) if threshold is None else threshold
    self.side = side
    self.confirmed = {}
    self.adapt_to_budget = adapt_to_budget
    self.slow_frames = 0

  def set_preview_size(self, reduced):
    if self.side not in ((256, 160), (192, 128)):
      raise ValueError("expected YOLOX Nano preview")
    side = (192, 128) if reduced else (256, 160)
    if side != self.side:
      self.grid, self.strides = output_grid(side)
      self.side = side

  def infer(self, image, threshold=None):
    batch = np.ascontiguousarray(image.transpose(2, 0, 1)[None], dtype=np.float32)
    out, = self.session.run(None, {"images": batch})
    return decode(out, self.grid, self.strides, self.threshold if threshold is None else threshold, include_signals=True)

  def detect_frame(self, frame):
    started = time.monotonic()
    image, viewport = padded_input(frame.image, self.side)
    overhead = frame.name == 'road' and getattr(self, 'adapt_to_budget', False)
    strip = add_detail_strip(image, viewport, frame.image, overhead=overhead) if self.side == INPUT else None
    boxes = self.infer(image, min(.15, self.threshold))
    if strip is not None:
      boxes = merge_detail_strip(boxes, viewport, strip, overhead=overhead)
    detections = self.confirm_frame(frame, boxes, viewport, self.threshold)
    if self.side == ROAD_INPUT and self.adapt_to_budget:
      # Two lenses share a 250 ms cycle with tracking and rendering. Keep room
      # for those stages and step down once if CPU inference repeatedly overruns.
      self.slow_frames = self.slow_frames + 1 if time.monotonic() - started > .10 else 0
      if self.slow_frames >= 3:
        self.side = INPUT
        self.threshold = CPU_THRESHOLD
        self.grid, self.strides = output_grid(INPUT)
        self.confirmed.clear()
    return detections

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
      if not strong and not matches and box['kind'] == 'traffic light' and box['score'] >= .30 and stamp - last <= 350_000_000:
        # An approaching overhead housing moves up by much of its height
        # between samples. Require a fresh, aligned anchor and current red pixels.
        x1, y1, x2, y2 = box['box']
        for i, (old, _) in enumerate(anchors):
          if old['kind'] != 'traffic light':
            continue
          a, b, c, d = old['box']
          if (abs(x1+x2-a-c) < .35*(c-a) and .8*(c-a) < x2-x1 < 1.4*(c-a)
              and .8*(d-b) < y2-y1 < 1.4*(d-b) and box_overlap(old['box'], box['box'])[0] >= .15):
            matches.append(i)
        if len(matches) == 1:
          from openpilot.selfdrive.ui.onroad.scene_signals import lamp_sample
          current = source_boxes([box], viewport)
          if not current or lamp_sample(frame.image, current[0][1])[0] != 'red':
            matches.clear()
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
