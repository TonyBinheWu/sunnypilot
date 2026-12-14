"""TW Preview 1. Single-owner tinygrad graphs for parked replay only."""
from hashlib import sha256
from pathlib import Path


def _usb_backend(device):
  # ETCW/lat2v expose a bool, newer tinygrad exposes a method.
  try:
    flag = getattr(device, 'is_usb', None)
    return (flag() if callable(flag) else flag) is True
  except Exception:
    return False


def for_chestnut(adapter, width, height, frame_info, *, parked_and_power_ok, construction=False, wide=False):
  # Called inside the existing GPU owner only. Never open a device to probe it.
  if not parked_and_power_ok() or not hasattr(adapter, 'frames') or getattr(adapter, 'device', '').split(':')[0] != 'AMD':
    return None
  from tinygrad import Device
  if Device.DEFAULT != adapter.device or not _usb_backend(Device[adapter.device]):
    return None
  detect = build(width, height, *frame_info[:3], construction=construction, wide=wide)

  def guarded(frames):
    if (frames is not adapter.frames or not parked_and_power_ok() or Device.DEFAULT != adapter.device
        or not _usb_backend(Device[adapter.device])):
      raise RuntimeError('lost parked replay admission or camera buffer ownership')
    return detect(frames)

  return guarded


def build(width, height, stride, y_rows, uv_rows, *, construction=False, wide=False):
  from tinygrad import Device
  desktop = not Path('/TICI').exists() and Device.DEFAULT == 'CUDA'
  if not desktop and not (Device.DEFAULT.split(':')[0] == 'AMD' and _usb_backend(Device[Device.DEFAULT])):
    raise RuntimeError('requires Chestnut or the CUDA development replay host')
  return _graph(width, height, stride, y_rows, uv_rows, construction=construction, wide=wide)


def _graph(width, height, stride, y_rows, uv_rows, *, construction=False, wide=False, shape_cache=None):
  from tinygrad import Device, Tensor, TinyJit, dtypes
  if wide and (construction or width < 6):
    raise ValueError('wide requires the road graph')
  edge = (width // 6) * 2
  input_width = 2*edge if wide else width
  target = (256, 256) if wide else (640, 384)
  if width % 2 or height % 2 or min(width, height) <= 0 or width > stride or height > y_rows or height > uv_rows * 2:
    raise ValueError('invalid NV12 layout')

  from tinygrad.nn.onnx import OnnxRunner
  from openpilot.selfdrive.ui.onroad import scene_yolox as y
  if construction:
    path = Path(__file__).resolve().parents[1] / 'carrot/web/vendor/road-detector/cone.onnx'
    data = path.read_bytes()
    if sha256(data).hexdigest() != '1d5f3cf69883e89ba6e2b3836a0b21623044e9a682f1f00dfbacac97b99baf94':
      raise ValueError('construction weights failed integrity check')
    w, h = 640, 640
  else:
    y.verified_model(y.ROAD_INPUT)
    scale = min(target[0] / input_width, target[1] / height)
    w, h = int(input_width * scale), int(height * scale)
    grid, strides = y.output_grid(target)
  graph = OnnxRunner(path if construction else y.model_spec(y.ROAD_INPUT)[0])

  if shape_cache is not None:
    # The null renderer cannot evaluate ONNX shape constants. Replay the
    # fixed-shape graph's constants from a separate desktop warm-up.
    graph._python_const_cache = shape_cache

  @TinyJit
  def infer(frames):
    road = frames[int(wide)].reshape(y_rows + uv_rows, stride)[:, :width]
    if wide:
      road = road[:, :edge].cat(road[:, -edge:], dim=1)
    y_plane = road[:height, :width].float().interpolate((h, w))
    uv = road[y_rows:y_rows+height//2, :width].reshape(height//2, input_width//2, 2).permute(2, 0, 1)
    chroma = uv.float().interpolate((h, w)) - 128
    luma = (y_plane - 16).maximum(0) * 1.164
    u, v = chroma[0], chroma[1]
    bgr = Tensor.stack(luma + 2.018*u, luma - .391*u - .813*v, luma + 1.596*v).clip(0, 255)
    if construction:
      pred = graph({'images': bgr.flip(0).unsqueeze(0) / 255.})['output0'][0].T
    else:
      image = bgr.pad((None, (0, target[1]-h), (0, target[0]-w)), value=114)
      pred = graph({'images': image.unsqueeze(0)})['output'][0]
    classes = pred[:, 4 if construction else 5:]
    scores = classes.max(axis=1, keepdim=True)
    if not construction:
      scores = scores * pred[:, 4:5]
    return pred[:, :4].cat(scores, classes.argmax(axis=1, keepdim=True).float(), dim=1).contiguous().realize()

  device = Device.DEFAULT

  def detect(frames):
    if frames.device != device or frames.dtype != dtypes.uint8 or frames.shape != (2, stride * (y_rows + uv_rows)):
      raise ValueError('expected resident ROAD/WIDE NV12 pair')
    import numpy as np
    z = infer(frames).numpy()
    if not np.isfinite(z).all():
      raise ValueError('invalid prediction')
    if construction:
      return construction_boxes(z)
    boxes = y.decode_candidates(z[:, :4], z[:, 4], z[:, 5].astype(np.int32), grid, strides, y.ROAD_THRESHOLD)
    decoded = y.source_boxes(boxes, (w, h))
    return unpack_edges(decoded, edge / width) if wide else decoded

  return detect


def construction_boxes(rows):
  import cv2
  import numpy as np
  result = []
  for label, name in ((6, 'cone'), (8, 'machinery')):
    boxes, scores = [], []
    selected = (rows[:, 5] == label) & (rows[:, 4] >= .5) & (rows[:, 4] <= 1)
    for x, y, w, h, score, _ in rows[np.flatnonzero(selected)]:
      if w > 0 and h > 0 and 0 <= x < 640 and 0 <= y < 640:
        boxes.append([float(i) / 640 for i in (x - w/2, y - h/2, w, h)])
        scores.append(float(score))
    if boxes:
      result.extend((name, tuple(boxes[i])) for i in cv2.dnn.NMSBoxes(boxes, scores, .49, .45)[:16])
  return result


def unpack_edges(boxes, fraction):
  from openpilot.selfdrive.ui.onroad.scene_yolox import box_overlap
  result, bodies = [], []
  for kind, (x, y, w, h) in boxes:
    # Never join parts of different objects across the synthetic seam.
    if x < 0 or x+w > 1 or x < .5 < x+w:
      continue
    # Candidates are sorted by score. At reduced resolution car/truck
    # hypotheses can survive the full-resolution decoder on the same pixels.
    if kind in ('car', 'truck', 'bus'):
      rect = (x, y, x+w, y+h)
      if any(box_overlap(rect, old)[0] >= .68 for old in bodies):
        continue
      bodies.append(rect)
    left = x * 2*fraction + (1-2*fraction if x >= .5 else 0)
    result.append((kind, (left, y, w * 2*fraction, h)))
  return result
