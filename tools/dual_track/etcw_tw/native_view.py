"""Desktop research only: ETCW at 512x352 with a learned spatial projection after the encoder's third stage."""
import argparse
import json
from pathlib import Path
import tempfile

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SHAPE
from openpilot.sunnypilot.modeld_v2.tw_view import dual_view
from . import distill, scenes
from .parked_dual import ROW_HASH

TAP = 'permute_73'
ROWS = 11
COLS = 16
CHANNELS = 1024


def desktop():
  from openpilot.common.device_inference import PHYSICAL
  if PHYSICAL:
    raise RuntimeError('research model is desktop only')


def extend(net):
  """Preserve all pixels through stage three. No input downscaling or cropping."""
  from onnx import numpy_helper
  graph = net.graph
  reshape, = (i for i in graph.initializer if i.name == 'val_47')
  if not np.array_equal(numpy_helper.to_array(reshape), [1, 12, 128, 256]):
    raise ValueError('incompatible image packing')
  reshape.CopyFrom(numpy_helper.from_array(np.array([1, 12, 176, 256], np.int64), name='val_47'))
  for value in (*graph.input, *graph.output):
    if value.name in ('state_img_q', 'new_img', 'next_state_img_q'):
      value.type.tensor_type.shape.dim[-2].dim_value = 176
  # Let ORT infer intermediate heights after each stride. Feature and action histories stay fixed.
  del graph.value_info[:]


def encoder(path, dest, full):
  import onnx
  from onnx import helper, TensorProto
  net, _ = distill.graph(path)
  if full:
    extend(net)
    net.graph.value_info.append(helper.make_tensor_value_info(TAP, TensorProto.FLOAT16, [1, CHANNELS, ROWS, COLS]))
  sub = onnx.utils.Extractor(net).extract_model(['new_img', 'state_img_q'], [TAP])
  if sub.graph.input[0].type.tensor_type.shape.dim[-2].dim_value != (176 if full else 128):
    raise ValueError('encoder shape mismatch')
  onnx.save(sub, dest)


def session(path):
  import onnxruntime as ort
  opts = ort.SessionOptions()
  opts.intra_op_num_threads = 2
  opts.inter_op_num_threads = 1
  opts.log_severity_level = 3
  runner = ort.InferenceSession(str(path), sess_options=opts, providers=['CUDAExecutionProvider'])
  runner.disable_fallback()
  if runner.get_providers()[0] != 'CUDAExecutionProvider':
    raise RuntimeError('desktop CUDA required')
  return runner


class SpatialFit:
  def __init__(self):
    self.gram = np.zeros((176, 176), dtype=np.float64)
    self.cross = np.zeros((176, 128), dtype=np.float64)
    self.count = 0

  def add(self, wide, ref):
    if wide.shape != (1, CHANNELS, 11, 16) or ref.shape != (1, CHANNELS, 8, 16):
      raise ValueError('invalid stage-three activation')
    x = wide.reshape(CHANNELS, 176).astype(np.float64)
    y = ref.reshape(CHANNELS, 128).astype(np.float64)
    if not np.isfinite(x).all() or not np.isfinite(y).all():
      raise ValueError('invalid activation')
    self.gram += x.T @ x
    self.cross += x.T @ y
    self.count += 1

  def solve(self):
    penalty = .02 * np.trace(self.gram)/176
    if self.count < 1 or not penalty > 0:
      raise ValueError('no paired features')
    weights = np.linalg.solve(self.gram + np.eye(176)*penalty, self.cross).astype(np.float16)
    if not np.isfinite(weights).all() or not np.all(weights.any(axis=1)):
      raise ValueError('nonfinite or discarded spatial cell')
    return weights


def video(folder, route, start, *, recover_ev6=False):
  if scenes.verify(folder) != route:
    raise ValueError('recording changed')
  log = folder/'rlog.zst'
  if recover_ev6:
    from .ev6_scans import Archive
    archive = Archive()
    pairs = archive.recover(scenes.selected_pairs(scenes.pairs(archive.read(scenes.events(log)), with_timing=True), start))
  else:
    pairs = scenes.selected_pairs(scenes.pairs(scenes.events(log), with_timing=True), start)
  road, wide = folder/'fcamera.hevc', folder/'ecamera.hevc'
  size = scenes.dimensions(road)
  if scenes.dimensions(wide) != size:
    raise ValueError('unpaired cameras')
  with scenes.stream(road, size, pairs[0][0], len(pairs)) as a, scenes.stream(wide, size, pairs[0][1], len(pairs)) as b:
    for i, pair in enumerate(pairs):
      yield i, size, pair, a(), b()


def aligned_view(size, wide, sx, sy):
  """Keep the complete Dual image at its trained stride phase, with two extra feature rows above and one below."""
  x, y = dual_view(size, wide, sx, sy)

  def edge(index, adjacent, count, top):
    # Extend each column along its calibrated image ray. Limit the extension
    # to the available sensor area. The center never shifts to fit the margins.
    dx = sx[index] - sx[adjacent]
    dy = sy[index] - sy[adjacent]
    if np.any(dy >= 0 if top else dy <= 0):
      raise ValueError('folded camera projection')
    room = y[index] if top else size[1]-1-y[index]
    length = np.clip(room / np.abs(dy), 0., count)
    steps = np.arange(1, count+1, dtype=np.float32)[:, None] / count
    offset = (steps[::-1] if top else steps) * length
    return x[index] + dx*offset, y[index] + dy*offset

  above = edge(0, 1, 64, True)
  below = edge(-1, -2, 32, False)
  return tuple(np.concatenate(parts) for parts in zip(above, (x, y), below, strict=True))


def sampling(size, rpy, full, aligned):
  if not full:
    return CameraWarp(size, rpy, expanded=False, periphery=dual_view)
  if aligned:
    return CameraWarp(size, rpy, expanded=False, periphery=aligned_view)
  return CameraWarp(size, rpy)


def learn(clips, path, folder, *, aligned=False):
  desktop()
  with tempfile.TemporaryDirectory(dir=folder) as tmp:
    models = []
    for full in (False, True):
      dest = Path(tmp)/'encoder.onnx'
      encoder(path, dest, full)
      models.append(session(dest))
  fit = SpatialFit()
  for segment, route, kind, split, first in clips:
    if split != 'development':
      continue
    # The frozen encoder reads the current and fourth preceding camera pair.
    recent = []
    for i, size, row, a, b in video(segment, route, first):
      recent.append((row[2], a, b))
      if len(recent) > 5:
        recent.pop(0)
      if i < 4 or i % 8 != 4:
        continue
      features = []
      for full, model in enumerate(models):
        def image(data, full=full, size=size):
          rpy, road, wide = data
          return sampling(size, rpy, full, aligned)(road, wide)
        current = image(recent[-1])
        queue = np.zeros((2, 5, *current.shape[1:]), dtype=np.uint8)
        queue[:, 1] = image(recent[0])
        features.append(model.run([TAP], {'new_img': current, 'state_img_q': queue})[0])
      fit.add(features[1], features[0])
    print(kind, fit.count, flush=True)
  return fit.solve()


def build(path, rowfile, weights, dest, full, *, before_norm=False, aligned=False):
  import onnx
  from onnx import numpy_helper
  desktop()
  net, head = distill.graph(path)
  distill.verified(rowfile, ROW_HASH)
  w = numpy_helper.to_array(head).copy()
  w[1] = np.load(rowfile, allow_pickle=False)
  head.CopyFrom(numpy_helper.from_array(w, name=head.name))
  for prop in net.metadata_props:
    if prop.key == 'model_checkpoint':
      prop.value += '-offline-352-spatial' if full else '-offline-dual-impala-v1'
      if full and before_norm:
        prop.value += '-pre-norm'
  if full:
    add_spatial(net, weights, before_norm=before_norm, aligned=aligned)
  onnx.save(net, dest)


def add_spatial(net, weights, *, before_norm, aligned):
  from onnx import helper, numpy_helper
  desktop()
  extend(net)
  net.metadata_props.add(key='view', value='offline-aligned-dual' if aligned else 'foveated')
  if weights.shape != (176, 128) or weights.dtype != np.float16 or not np.isfinite(weights).all():
    raise ValueError('invalid spatial weights')
  g = net.graph
  # Compare the same spatial weights either side of the final stage-three LayerNorm.
  source = 'add_32' if before_norm else TAP
  index, = (i for i, n in enumerate(g.node) if source in n.input)
  if g.node[index].op_type != ('Transpose' if before_norm else 'Conv'):
    raise ValueError('unexpected encoder')
  g.node[index].input[0] = 'tw_mapped'
  for key, arr in (('tw_dims', [1, CHANNELS, 176]), ('tw_weights', weights), ('tw_out', [1, CHANNELS, 8, 16])):
    g.initializer.append(numpy_helper.from_array(np.asarray(arr), name=key))
  for offset, (op, a, b, result) in enumerate([('Reshape', source, 'tw_dims', 'tw_flat'),
                                               ('MatMul', 'tw_flat', 'tw_weights', 'tw_projected'),
                                               ('Reshape', 'tw_projected', 'tw_out', 'tw_mapped')]):
    g.node.insert(index+offset, helper.make_node(op, [a, b], [result]))


def compare(models, folder, route, first, *, aligned=False):
  path = folder/'rlog.zst'
  seconds = scenes.vehicle_long_time(scenes.events(path))
  labels = scenes.references(path)
  for model in models:
    model.set_long_time(seconds)
    model.reset(1)
  values = []
  actual = []
  last = None
  for i, size, pair, a, b in video(folder, route, first):
    if pair[2] != last:
      last = pair[2]
      warps = tuple(sampling(size, last, full, aligned) for full in (False, True))
    outputs = [model.predict(0, warp(a, b), False)[0] for model, warp in zip(models, warps, strict=True)]
    if i >= scenes.WARMUP:
      actual.append(scenes.target(labels, pair[7], seconds))
      values.append([[*p[distill.SLICES['action']][:2], *p[distill.SLICES['lead_prob']]] for p in outputs])
  results = np.array(values, dtype=float)
  results[:, :, 2:] = 1/(1+np.exp(-np.clip(results[:, :, 2:], -60, 60)))
  if results.shape != (scenes.COUNT, 2, 5):
    raise ValueError('incomplete validation clip')
  mae = np.abs(results[:, :, 1]-np.array(actual)[:, None]).mean(axis=0)
  diff = np.abs(np.diff(results[:, :, 1], axis=0)).mean(axis=0)
  return [*mae, *diff, np.abs(results[:, 0, 0]-results[:, 1, 0]).mean(), np.abs(results[:, 0, 2:]-results[:, 1, 2:]).mean()]


def evaluate(clips, path, rowfile, weights, folder, *, before_norm=False, aligned=False):
  models = []
  with tempfile.TemporaryDirectory(dir=folder) as tmp:
    for full in (False, True):
      file = Path(tmp)/'desktop.onnx'
      build(path, rowfile, weights, file, full, before_norm=before_norm, aligned=aligned)
      models.append(distill.Probe(file))
  if models[1].states['state_img_q'][0] != (2, 5, *SHAPE[1:]):
    raise ValueError('invalid full height history')
  groups = {kind: [] for kind in (*scenes.SCENES, 'all')}
  for segment, route, kind, split, first in clips:
    if split == 'validation':
      metrics = compare(models, segment, route, first, aligned=aligned)
      print(kind, metrics, flush=True)
      groups[kind].append(metrics)
      groups['all'].append(metrics)
  if not all(groups.values()):
    raise ValueError('missing validation scene')
  report = {k: {'clips': len(v), 'improved': sum(int(row[1] < row[0]) for row in v),
                'means': np.mean(v, axis=0).tolist(), 'per_clip': v} for k, v in groups.items()}
  with (folder/('before-norm.json' if before_norm else 'native.json')).open('x') as f:
    json.dump(report, f, indent=2, allow_nan=False)
  print(report)


def main():
  desktop()
  parser = argparse.ArgumentParser(description=__doc__)
  for arg in ('dataset', 'panel', 'onnx', 'row', 'output'):
    parser.add_argument('--'+arg, type=Path, required=True)
  parser.add_argument('--before-norm', action='store_true')
  parser.add_argument('--aligned', action='store_true')
  args = parser.parse_args()
  clips = scenes.panel(args.dataset, json.loads(args.panel.read_text(encoding='utf8')))
  distill.verified(args.row, ROW_HASH)
  args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
  weights = learn(clips, args.onnx, args.output, aligned=args.aligned)
  np.save(args.output/'spatial.npy', weights, allow_pickle=False)
  evaluate(clips, args.onnx, args.row, weights, args.output, before_norm=args.before_norm, aligned=args.aligned)


if __name__ == '__main__':
  main()
