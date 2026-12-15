"""Desktop-only ETCW Dual longitudinal distillation. No runtime registration or vehicle interfaces."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp
from openpilot.sunnypilot.modeld_v2.tw_view import dual_view
from . import scenes
from .decoder import SLICES, verify_base
from .paired import SceneONNX

IMPALA = '4372a461bf5f28e4b85d9e9c9606f7c4d20430e195e4bba87b3db7d76c1f776d'
HEAD = 'model.on_policy.residual_hydra.final_layer.residual_action.weight'
LONG = SLICES['action'].start + 1


def verified(path, expected):
  with path.open('rb') as f:
    if hashlib.file_digest(f, 'sha256').hexdigest() != expected:
      raise ValueError('wrong ONNX checkpoint')


def graph(path):
  import onnx
  verified(path, SceneONNX.sha256)
  net = onnx.load(path, load_external_data=False)
  head, = (w for w in net.graph.initializer if w.name == HEAD)
  gemm, = (node for node in net.graph.node if HEAD in node.input)
  if tuple(head.dims) != (2, 512) or head.data_type != onnx.TensorProto.FLOAT16 or gemm.input[0] != 'add_75':
    raise ValueError('unexpected residual action head')
  return net, head


class Probe(SceneONNX):
  """Keep a separate recurrent state per view. Copy only the scored head features to the CPU."""
  def __init__(self, path, tap=False):
    import onnxruntime as ort
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    self.session = ort.InferenceSession(str(path), sess_options=opts, providers=['CUDAExecutionProvider'])
    self.session.disable_fallback()
    if self.session.get_providers()[0] != 'CUDAExecutionProvider':
      raise RuntimeError('CUDA required for desktop replay')
    self.states = {i.name: (tuple(i.shape), np.uint8 if i.name == 'state_img_q' else np.float32)
                   for i in self.session.get_inputs() if i.name.startswith('state_')}
    self.fixed = self.fixed_inputs()
    self.names = ['outputs', *('next_'+k for k in self.states)]
    self.tap = tap

  def signature(self):
    def signature(nodes):
      return [(i.name, i.type, i.shape) for i in nodes if i.name != 'add_75']
    return (signature(self.session.get_inputs()), signature(self.session.get_outputs()),
            self.session.get_modelmeta().custom_metadata_map['output_slices'])

  def predict(self, lane, image, score):
    io = self.session.io_binding()
    io.bind_cpu_input('new_img', image)
    for name, value in self.fixed.items():
      io.bind_cpu_input(name, value)
    for name, value in self.history[lane].items():
      io.bind_ortvalue_input(name, value)
    io.bind_output('outputs', 'cpu')
    for name in self.names[1:]:
      io.bind_output(name, 'cuda', 0)
    if self.tap and score:
      io.bind_output('add_75', 'cpu')
    self.session.run_with_iobinding(io)
    packet, *states = io.get_outputs()
    features = states.pop().numpy().reshape(512) if self.tap and score else None
    self.history[lane] = dict(zip(self.states, states, strict=True))
    output = packet.numpy()
    if output.shape != (1, 18452) or not np.isfinite(output).all():
      raise ValueError('invalid model result')
    return output[0], features


def clip(models, folder, route, first):
  if scenes.verify(folder) != route:
    raise ValueError('segment changed')
  path = folder/'rlog.zst'
  rows = scenes.selected_pairs(scenes.pairs(scenes.events(path), with_timing=True), first)
  labels = scenes.references(path)
  seconds = scenes.vehicle_long_time(scenes.events(path))
  truth = [scenes.target(labels, row[7], seconds) for row in rows[scenes.WARMUP:]]
  road, wide = folder/'fcamera.hevc', folder/'ecamera.hevc'
  size = scenes.dimensions(road)
  if scenes.dimensions(wide) != size:
    raise ValueError('mismatched cameras')
  for model in models:
    model.set_long_time(seconds)
    model.reset(1)
  prev = None
  features, preds = [], []
  unchanged = hashlib.sha256()
  with scenes.stream(road, size, rows[0][0], len(rows)) as read_a, scenes.stream(wide, size, rows[0][1], len(rows)) as read_b:
    for n, row in enumerate(rows):
      if row[2] != prev:
        prev = row[2]
        dual = CameraWarp(size, prev, expanded=False, periphery=dual_view)
        stock = CameraWarp(size, prev, expanded=False)
      a, b = read_a(), read_b()
      score = n >= scenes.WARMUP
      out, hidden = models[0].predict(0, dual(a, b), score)
      unchanged.update(out[:LONG].tobytes())
      unchanged.update(out[LONG+1:].tobytes())
      if len(models) == 2:
        teacher, _ = models[1].predict(0, stock(a, b), score)
      if score:
        preds.append([out[LONG], teacher[LONG] if len(models) == 2 else 0.])
        if hidden is not None:
          features.append(hidden)
  return {'y': np.asarray(truth), 'pred': np.asarray(preds), 'x': np.asarray(features), 'unchanged': unchanged.hexdigest()}


def collect(args, clips, folder):
  import onnx
  verified(args.teacher, IMPALA)
  net, _ = graph(args.onnx)
  tap, = (v for v in net.graph.value_info if v.name == 'add_75')
  net.graph.output.append(tap)
  with tempfile.TemporaryDirectory(dir=folder) as tmp:
    file = Path(tmp)/'tapped.onnx'
    onnx.save(net, file)
    del net
    student = Probe(file, tap=True)
  teacher = Probe(args.teacher)
  if student.signature() != teacher.signature():
    raise ValueError('incompatible inputs, recurrent state or output semantics')
  for i, (segment, route, kind, split, start) in enumerate(clips):
    data = clip([student, teacher], segment, route, start)
    np.savez(folder/f'{i}.npz', **data, kind=kind, split=split)
    print('paired', i+1, split, kind, flush=True)


def fit(samples, original):
  """Ridge distillation on development routes only. Preserve the teacher-independent heads."""
  if not samples or any(str(s['split']) != 'development' for s in samples):
    raise ValueError('development split required')
  if {str(s['kind']) for s in samples} != set(scenes.SCENES):
    raise ValueError('missing development scenes')
  x, pred, y = (np.concatenate([s[k] for s in samples]).astype(np.float64) for k in ('x', 'pred', 'y'))
  n = len(samples)*scenes.COUNT
  if x.shape != (n, 512) or pred.shape != (n, 2) or y.shape != (n,) or original.shape != (512,):
    raise ValueError('unexpected feature dimensions')
  if not all(np.isfinite(v).all() for v in (x, pred, y, original)):
    raise ValueError('invalid training inputs')
  dual, teacher = pred.T
  closer = np.abs(teacher-y) < np.abs(dual-y)
  # Teacher disagreement is not ground truth. Retain Dual where the teacher was worse.
  residual = np.where(closer, .5*np.clip(teacher-dual, -.4, .4), 0.)
  gram = x.T @ x
  penalty = 3.*np.trace(gram)/len(gram)
  if not penalty > 0 or not np.any(residual):
    raise ValueError('no usable teacher signal')
  delta = np.linalg.solve(gram + penalty*np.eye(len(gram)), x.T @ residual)
  radius = .25*np.linalg.norm(original.astype(float))
  delta *= min(1., radius/max(float(np.linalg.norm(delta)), 1e-12))
  updated = (original.astype(float)+delta).astype(np.float16)
  if np.array_equal(updated, original) or not np.isfinite(updated).all():
    raise ValueError('invalid distilled row')
  return updated, int(closer.sum())


def train(path, samples, folder):
  from onnx import numpy_helper
  net, head = graph(path)
  weights = numpy_helper.to_array(head).copy()
  new, count = fit(samples, weights[1])
  weights[1] = new
  head.CopyFrom(numpy_helper.from_array(weights, name=HEAD))
  # Mark the derivative distinctly. The original checkpoint and catalog are never overwritten.
  for prop in net.metadata_props:
    if prop.key == 'model_checkpoint':
      prop.value += '-offline-dual-impala-v1'
  with (folder/'candidate.onnx').open('xb') as file:
    file.write(net.SerializeToString())
  print('teacher samples', count, flush=True)


def evaluate(folder, clips):
  candidate = Probe(folder/'candidate.onnx')
  reports = {kind: [] for kind in (*scenes.SCENES, 'all')}
  for i, (segment, route, kind, split, start) in enumerate(clips):
    if split != 'validation':
      continue
    with np.load(folder/f'{i}.npz', allow_pickle=False) as sample:
      data = clip([candidate], segment, route, start)
      if str(sample['split']) != split or str(sample['kind']) != kind or not np.array_equal(data['y'], sample['y']):
        raise ValueError('validation clip mismatch')
      if data['unchanged'] != str(sample['unchanged']):
        raise ValueError('non-longitudinal model outputs changed')
      actions = np.column_stack((sample['pred'], data['pred'][:, 0]))
      mae = np.abs(actions-data['y'][:, None]).mean(axis=0)
      change = np.abs(np.diff(actions, axis=0)).mean(axis=0)
      for group in (kind, 'all'):
        reports[group].append([*mae, *change])
      print('verified', i+1, kind, flush=True)
  if not all(reports.values()):
    raise ValueError('incomplete evaluation')
  return {k: {'clips': len(rows), 'improved_vs_dual': sum(int(r[2] < r[0]) for r in rows),
              'accel_mae': np.mean(rows, axis=0)[:3].tolist(), 'frame_delta': np.mean(rows, axis=0)[3:].tolist()}
          for k, rows in reports.items()}


def main():
  from openpilot.common.device_inference import PHYSICAL
  if PHYSICAL:
    raise RuntimeError('ETCW distillation is for desktop analysis only')
  parser = argparse.ArgumentParser(description=__doc__)
  for arg in ('dataset', 'panel', 'model', 'onnx', 'teacher', 'output'):
    parser.add_argument('--'+arg, type=Path, required=True)
  args = parser.parse_args()
  verify_base(args.model)
  clips = scenes.panel(args.dataset, json.loads(args.panel.read_text(encoding='utf8')))
  args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
  with tempfile.TemporaryDirectory(dir=args.output) as tmp:
    folder = Path(tmp)
    collect(args, clips, folder)
    samples = []
    for i, (_, _, _, split, _) in enumerate(clips):
      if split == 'development':
        with np.load(folder/f'{i}.npz', allow_pickle=False) as sample:
          samples.append(dict(sample))
    train(args.onnx, samples, folder)
    report = evaluate(folder, clips)
    # Retain the single fitted row and metrics privately, never a live model.
    save_result(folder/'candidate.onnx', args.output, report)


def save_result(candidate, output, report):
  import onnx
  net = onnx.load(candidate, load_external_data=False)
  row, = (onnx.numpy_helper.to_array(w)[1] for w in net.graph.initializer if w.name == HEAD)
  with (output/'offline-row.npy').open('xb') as file:
    np.save(file, row, allow_pickle=False)
  result = {'desktop_only': True, 'student_onnx': SceneONNX.sha256, 'teacher_onnx': IMPALA, 'layer': HEAD, 'row': 1,
            'order': ['ETCW Dual', 'Impala stock', 'ETCW Dual distilled'], 'validation': report}
  with (output/'summary.json').open('x') as file:
    json.dump(result, file, allow_nan=False, indent=2)
  print(json.dumps(result))


if __name__ == '__main__':
  main()
