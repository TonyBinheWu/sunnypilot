"""Offline CPU-only YOLOX Nano calibration and detection benchmark on COCO128."""
import argparse
from collections import Counter
from pathlib import Path
import time

import cv2
import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static

from openpilot.selfdrive.ui.onroad import scene_yolox as y

SIZE = (256, 160)
CLASSES = ('person', 'bicycle', 'car', 'motorcycle', 'bus', 'truck')


class Calibration(CalibrationDataReader):
  def __init__(self, images):
    self.paths = iter(images)

  def get_next(self):
    p = next(self.paths, None)
    if p is None:
      return None
    image, _ = y.padded_input(cv2.imread(str(p)), SIZE)
    return {'images': np.ascontiguousarray(image.transpose(2, 0, 1)[None], dtype=np.float32)}


def build(paths, out, mode):
  graph = onnx.load_from_string(y.verified_model(SIZE))
  for dim, value in zip(graph.graph.input[0].type.tensor_type.shape.dim, (1, 3, *SIZE[::-1]), strict=True):
    dim.dim_value = value
  if mode == 'fp32':
    onnx.save(graph, out)
    return
  graph = onnx.version_converter.convert_version(graph, 13)
  if mode == 'weights':
    # Constant per-output-channel dequantization can be folded at session startup.
    weights = {n.input[1] for n in graph.graph.node if n.op_type == 'Conv'}
    for t in list(graph.graph.initializer):
      if t.name not in weights:
        continue
      w = onnx.numpy_helper.to_array(t)
      scale = np.maximum(abs(w).max(axis=(1, 2, 3)) / 127, np.finfo(np.float32).tiny)
      q = np.clip(np.rint(w / scale[:, None, None, None]), -127, 127).astype(np.int8)
      names = [t.name + suffix for suffix in ('_q', '_scale', '_zero')]
      for data, name in zip((q, scale, np.zeros_like(scale, dtype=np.int8)), names, strict=True):
        graph.graph.initializer.append(onnx.numpy_helper.from_array(data, name))
      graph.graph.node.insert(0, onnx.helper.make_node('DequantizeLinear', names, [t.name], axis=0))
      graph.graph.initializer.remove(t)
    onnx.checker.check_model(graph)
    onnx.save(graph, out)
    return
  heads = [n.name for n in graph.graph.node if n.op_type == 'Conv' and
           next(t for t in graph.graph.initializer if t.name == n.input[1]).dims[0] in (1, 4, 80)]
  if mode.startswith('ularge'):
    cutoff = int(mode[6:])
    sizes = {t.name: np.prod(t.dims) for t in graph.graph.initializer}
    heads = [n.name for n in graph.graph.node if n.op_type == 'Conv' and sizes[n.input[1]] < cutoff]
  quantize_static(graph, str(out), Calibration(paths), quant_format=QuantFormat.QDQ,
                  op_types_to_quantize=['Conv'], per_channel=True,
                  nodes_to_exclude=[] if mode == 'u8' else heads,
                  activation_type=QuantType.QUInt8 if mode.startswith('u') else QuantType.QInt8,
                  weight_type=QuantType.QInt8, calibration_providers=['CPUExecutionProvider'])
  onnx.checker.check_model(str(out))


def evaluate(paths, model):
  opts = ort.SessionOptions()
  opts.intra_op_num_threads = opts.inter_op_num_threads = 1
  opts.enable_cpu_mem_arena = opts.enable_mem_pattern = False
  for group in ('inter', 'intra'):
    opts.add_session_config_entry(f'session.{group}_op.allow_spinning', '0')
  session = ort.InferenceSession(str(model), opts, providers=['CPUExecutionProvider'])
  grid, strides = y.output_grid(SIZE)
  stats = Counter()
  times = []
  for i, path in enumerate(paths[:5] + paths):
    image = cv2.imread(str(path))
    start = time.perf_counter()
    resized, viewport = y.padded_input(image, SIZE)
    tensor = np.ascontiguousarray(resized.transpose(2, 0, 1)[None], dtype=np.float32)
    output, = session.run(None, {'images': tensor})
    if not np.isfinite(output).all():
      raise ValueError('non-finite predictions')
    boxes = y.source_boxes(y.decode(output, grid, strides, .45, include_signals=True), viewport)
    elapsed = (time.perf_counter() - start) * 1000
    if i < 5:
      continue
    times.append(elapsed)
    truth = []
    label = path.parents[2] / 'labels' / path.parent.name / (path.stem + '.txt')
    for line in label.read_text().splitlines() if label.exists() else []:
      k, x, yy, w, h = map(float, line.split())
      name = y.NAMES.get(int(k))
      if name in CLASSES:
        stats[name, 'gt'] += 1
        truth.append((name, (x-w/2, yy-h/2, x+w/2, yy+h/2)))
    for name, (x, yy, w, h) in boxes:
      if name not in CLASSES:
        continue
      stats[name, 'pred'] += 1
      iou, idx = max(((y.box_overlap((x, yy, x+w, yy+h), b)[0], j) for j, (k, b) in enumerate(truth)
                      if k == name), default=(0., -1))
      if iou >= .5:
        stats[name, 'tp'] += 1
        truth.pop(idx)
  print(model.name, model.stat().st_size, 'p50/p95 ms', np.percentile(times, [50, 95]).round(2),
        'TP/pred/gt', {k: tuple(stats[k, m] for m in ('tp', 'pred', 'gt')) for k in CLASSES}, flush=True)


if __name__ == '__main__':
  parser = argparse.ArgumentParser()
  parser.add_argument('dataset', type=Path)
  parser.add_argument('out', type=Path)
  args = parser.parse_args()
  args.out.mkdir(parents=True, exist_ok=True)
  images = sorted((args.dataset / 'images/train2017').glob('*.jpg'))
  if len(images) != 128:
    parser.error('expected COCO128')
  cv2.setNumThreads(1)
  y.verified_model(SIZE)
  evaluate(images[32:], y.MODEL)
  for variant in ('fp32', 'weights', 'ularge65536', 'ularge32768', 'ularge16384', 'ularge8192', 'u8', 'u8mixed', 's8mixed'):
    target = args.out / (variant + '.onnx')
    build(images[:32], target, variant)
    evaluate(images[32:], target)
