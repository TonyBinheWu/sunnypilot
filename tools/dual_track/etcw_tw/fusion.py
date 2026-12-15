"""Fusion TW. Independent, desktop-only longitudinal experiments on paired camera recordings."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

import numpy as np

from openpilot.common import sunny_models
from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS, projection_indices, road_context
from openpilot.sunnypilot.modeld_v2.tw_view import ROAD_FROM_LIGHT
from . import distill, native_view, scenes
from .decoder import SLICES
from .paired import SceneONNX

# Checksums are bound to the selected training export, not merely to a file name.
CHEDDAR = '97e0782a966be938b865c6864e0ad855dba817a5404147e3976055f5902a24a2'
KRONOS = '76d4887011d6a1fa0e479bfe231483c5e82c879923e1e24aae266be5ef1a66e5'
CONTRACTS = {
  'cheddar': ('sunny-limit-910-dfd53f4dec', CHEDDAR, 1),
  'kronos': ('sunny-limit-935-33b583c624', KRONOS, 162),
  # Catalog 876 points to a compiled USB GPU archive, not an ONNX graph.
  'fidx': ('sunny-28-21-9be99d2ffb', None, 0),
}


def desktop():
  from openpilot.common.device_inference import PHYSICAL
  if PHYSICAL:
    raise RuntimeError('Fusion TW requires a separate desktop')


def road_light(size, rpy):
  camera = DEVICE_CAMERAS[SENSORS[size]].fcam
  matrix = get_warp_matrix(rpy, camera.intrinsics, False).astype(np.float32)
  index, clipped = projection_indices(size, False, (matrix @ ROAD_FROM_LIGHT).astype(np.float32), False, False, None)
  if clipped >= 1.:
    raise ValueError('unusable road light view')
  return index


def packet_ref(parts):
  header, blob = parts['run']
  check = header['check']

  def array(spec):
    return np.frombuffer(blob[slice(*spec['data'])], spec['dtype']).reshape(spec['shape']).copy()

  inputs = {key[0]: array(spec) for key, spec, _ in check['inputs'] if key[0] != 'output_buffers'}
  return inputs, array(check['outputs'][0])


class Teacher(SceneONNX):
  """Replay only authenticated, matching graphs, with independent recurrent state."""
  def __init__(self, name, binary, graph):
    desktop()
    import onnxruntime as ort
    from openpilot.sunnypilot.modeld_v2.helpers import read_parts
    key, sha, self.width = CONTRACTS[name]
    if sha is None:
      raise ValueError('verified ONNX export required for this teacher')
    distill.verified(binary, sunny_models.catalog()[key]['sha256'])
    distill.verified(graph, sha)
    parts, extras = read_parts(str(binary))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    self.session = ort.InferenceSession(str(graph), sess_options=opts, providers=['CUDAExecutionProvider'])
    self.session.disable_fallback()
    meta = self.session.get_modelmeta().custom_metadata_map
    if self.session.get_providers()[0] != 'CUDAExecutionProvider' or any(
        meta[k] != extras['metadata']['metadata'][k] for k in ('model_checkpoint', 'output_slices')):
      raise ValueError('mismatched teacher or backend')
    for specs, nodes in [('input_specs', self.session.get_inputs()), ('output_specs', self.session.get_outputs())]:
      if {k: tuple(v[0]) for k, v in extras[specs].items()} != {node.name: tuple(node.shape) for node in nodes}:
        raise ValueError('teacher interface mismatch')
    self.states = {k: (shape, np.dtype(dtype)) for k, (shape, dtype, _) in extras['input_specs'].items() if k.startswith('state_')}
    self.names = ['outputs', *('next_'+k for k in self.states)]
    self.fixed = self.fixed_inputs()
    sample, ref = packet_ref(parts)
    actual, = self.session.run(['outputs'], sample)
    if actual.shape != (1, 2580) or not np.isfinite(actual).all():
      raise ValueError('unexpected teacher outputs')
    err = np.abs(actual[0, distill.LONG-1:distill.LONG+1]-ref[0, distill.LONG-1:distill.LONG+1])
    if not np.isfinite(err).all() or err.max() > .02:
      raise ValueError('failed teacher action reference')
    self.check_error = err.tolist()

  def step(self, image, light, context):
    io = self.session.io_binding()
    for k, v in dict(self.fixed, new_img=image, light_img=light, speed_limit=context).items():
      io.bind_cpu_input(k, v)
    for k, v in self.history[0].items():
      io.bind_ortvalue_input(k, v)
    io.bind_output('outputs', 'cpu')
    for name in self.names[1:]:
      io.bind_output(name, 'cuda', 0)
    self.session.run_with_iobinding(io)
    output, *states = io.get_outputs()
    self.history[0] = dict(zip(self.states, states, strict=True))
    packet = output.numpy()
    if not np.isfinite(packet).all():
      raise ValueError('invalid teacher packet')
    return packet[0, SLICES['action']][:2].copy()


def replay(teacher, clip, *, recover_ev6=False):
  folder, route, _, _, first = clip
  teacher.set_long_time(scenes.vehicle_long_time(scenes.events(folder/'rlog.zst')))
  teacher.reset(1)
  prev = None
  pred, counts = [], [0, 0]
  for i, size, pair, a, b in native_view.video(folder, route, first, recover_ev6=recover_ev6):
    if pair[2] != prev:
      prev = pair[2]
      stock = CameraWarp(size, prev, expanded=False)
      index = road_light(size, prev)
    full = road_context(pair[5], pair[4], 162)
    counts[0] += int(full[1])
    counts[1] += int(teacher.width == 162 and full[6::5].any())
    context = full[None] if teacher.width == 162 else road_context(pair[5], (), 1)
    action = teacher.step(stock(a, b), a[index][None], context)
    if i >= scenes.WARMUP:
      pred.append(action)
  if len(pred) != scenes.COUNT:
    raise ValueError('incomplete teacher replay')
  return np.asarray(pred), counts


def collect(clips, folder, name, binary, graph, *, recover_ev6=False):
  teacher = Teacher(name, binary, graph)
  print(name, 'reference action absolute error', teacher.check_error, flush=True)
  for i, clip in enumerate(clips):
    values, counts = replay(teacher, clip, recover_ev6=recover_ev6)
    np.savez(folder/f'{name}-{i}.npz', actions=values, counts=counts, reference=teacher.check_error)
    print('teacher', name, i, clip[2:4], counts, flush=True)


def base(clips, folder, graph):
  import onnx
  net, _ = distill.graph(graph)
  tap, = (v for v in net.graph.value_info if v.name == 'add_75')
  net.graph.output.append(tap)
  with tempfile.TemporaryDirectory(dir=folder) as tmp:
    file = Path(tmp)/'tapped.onnx'
    onnx.save(net, file)
    del net
    model = distill.Probe(file, tap=True)
  for i, (segment, route, kind, split, start) in enumerate(clips):
    data = distill.clip([model], segment, route, start)
    np.savez(folder/f'base-{i}.npz', **data, split=split, kind=kind)
    print('base', i, split, kind, flush=True)


def agree(pred, teachers, y):
  """Prefer Dual on disagreement. Never combine lateral predictions or use future labels at inference."""
  n = scenes.COUNT
  if (pred.shape != (n,) or y.shape != (n,) or teachers.ndim != 2 or teachers.shape[0] != n or
      not 1 <= teachers.shape[1] <= len(CONTRACTS) or not all(np.isfinite(a).all() for a in (pred, teachers, y))):
    raise ValueError('invalid paired teacher outputs')
  better = np.abs(teachers-y[:, None]) < np.abs(pred-y)[:, None]
  delta = np.where(better, teachers-pred[:, None], 0.)
  # Each missing vote stays at the baseline. Do not cancel braking with an opposite vote.
  conflict = (delta.min(axis=1) < 0) & (delta.max(axis=1) > 0)
  return np.where(conflict, pred, pred + delta.mean(axis=1))


def sample(folder, i, names, split, kind):
  with np.load(folder/f'base-{i}.npz', allow_pickle=False) as f:
    row = dict(f)
  if str(row['split']) != split or str(row['kind']) != kind:
    raise ValueError('different sample partition')
  votes = []
  for name in names:
    with np.load(folder/f'{name}-{i}.npz', allow_pickle=False) as f:
      actions = f['actions']
    if actions.shape != (scenes.COUNT, 2) or not np.isfinite(actions).all():
      raise ValueError('invalid teacher actions')
    votes.append(actions[:, 1])
  row['pred'] = np.column_stack([row['pred'][:, 0], *votes]).astype(np.float64)
  return row


def train(graph, clips, folder, names):
  desktop()
  import onnx
  if not names or len(set(names)) != len(names) or not set(names) <= CONTRACTS.keys():
    raise ValueError('invalid teacher set')
  partitions = {split: {route for _, route, _, role, _ in clips if role == split} for split in scenes.SPLITS}
  if not all(partitions.values()) or partitions['development'] & partitions['validation']:
    raise ValueError('missing or overlapping routes')
  training = []
  for i, (_, _, kind, split, _) in enumerate(clips):
    if split == 'development':
      row = sample(folder, i, names, split, kind)
      before = row['pred'][:, 0]
      target = agree(before, row['pred'][:, 1:], row['y'])
      training.append({**row, 'pred': np.column_stack((before, target))})
  net, head = distill.graph(graph)
  weights = onnx.numpy_helper.to_array(head).copy()
  weights[1], count = distill.fit(training, weights[1])
  head.CopyFrom(onnx.numpy_helper.from_array(weights, name=distill.HEAD))
  for prop in net.metadata_props:
    if prop.key == 'model_checkpoint':
      prop.value += '-offline-fusion-tw-v1-' + '-'.join(names)
  with (folder/'candidate.onnx').open('xb') as file:
    file.write(net.SerializeToString())
  return weights[1], count


def evaluate(clips, folder, names):
  desktop()
  model = distill.Probe(folder/'candidate.onnx')
  groups = {key: [] for key in (*scenes.SCENES, 'all')}
  counts = {name: [0, 0] for name in names}
  for i, (segment, route, kind, split, start) in enumerate(clips):
    for name in names:
      with np.load(folder/f'{name}-{i}.npz', allow_pickle=False) as src:
        counts[name] = (np.asarray(counts[name])+src['counts']).tolist()
    if split != 'validation':
      continue
    ref = sample(folder, i, names, split, kind)
    run = distill.clip([model], segment, route, start)
    if str(ref['unchanged']) != run['unchanged'] or not np.array_equal(ref['y'], run['y']):
      raise ValueError('reference or non-longitudinal outputs changed')
    all_pred = np.column_stack((ref['pred'], run['pred'][:, 0]))
    errors = np.abs(all_pred-ref['y'][:, None])
    record = (errors.mean(axis=0), np.abs(np.diff(all_pred, axis=0)).mean(axis=0), errors.max(axis=0))
    for group in (kind, 'all'):
      groups[group].append(record)
    print('verified', i, kind, flush=True)
  if not all(groups.values()):
    raise ValueError('incomplete validation set')
  results = {}
  for name, rows in groups.items():
    mae, change, peak = np.stack(rows).transpose(1, 0, 2)
    results[name] = {'clips': len(rows), 'improved': int(np.sum(mae[:, -1] < mae[:, 0])),
                     'mae': mae.mean(0).tolist(), 'mean_frame_delta': change.mean(0).tolist(),
                     'peak_abs_error': peak.max(0).tolist(), 'per_clip_mae': mae.tolist()}
  return results, counts


def teacher_source(folder, clips, name):
  source = set()
  for i in range(len(clips)):
    with np.load(folder/f'{name}-{i}.npz', allow_pickle=False) as f:
      source.add(CONTRACTS[name][1] if 'reference' in f else 'device_capture')
  if len(source) != 1 or None in source:
    raise ValueError('inconsistent teacher source')
  return source.pop()


def finish(graph, clips, folder, names, output, *, recover_ev6=False):
  row, count = train(graph, clips, folder, names)
  results, coverage = evaluate(clips, folder, names)
  filename = output/'offline-row.npy'
  with filename.open('xb') as file:
    np.save(file, row, allow_pickle=False)
  report = {'desktop_only': True, 'driving_validated': False, 'student': SceneONNX.sha256,
            'row_sha256': hashlib.sha256(filename.read_bytes()).hexdigest(),
            'teacher_catalog_hashes': {k: sunny_models.catalog()[CONTRACTS[k][0]]['sha256'] for k in names},
            'teacher_sources': {k: teacher_source(folder, clips, k) for k in names},
            'omitted': sorted(CONTRACTS.keys()-set(names)), 'training_votes': count,
            'development_clips': sum(c[3] == 'development' for c in clips), 'warmup': scenes.WARMUP, 'scored_per_clip': scenes.COUNT,
            'kronos_radar': ('ev6_can_replay' if recover_ev6 else 'native') if 'kronos' in names else None,
            'limit_radar_frames_including_warmup': coverage, 'order': ['Dual', *names, 'Fusion TW'], 'validation': results}
  with (output/'summary.json').open('x') as file:
    json.dump(report, file, indent=2, allow_nan=False)
  print('MAE', results['all']['mae'], flush=True)


def main():
  desktop()
  parser = argparse.ArgumentParser(description=__doc__)
  for key in ('dataset', 'panel', 'onnx', 'output'):
    parser.add_argument('--'+key, required=True, type=Path)
  for name in ('cheddar', 'kronos'):
    parser.add_argument('--'+name, nargs=2, type=Path, metavar=('COMPILED', 'ONNX'))
  parser.add_argument('--recover-ev6', action='store_true', help='use archived EV6 CAN for Kronos only')
  parser.add_argument('--kronos-captures', type=Path)
  parser.add_argument('--fidx-captures', type=Path)
  args = parser.parse_args()
  if args.kronos and args.kronos_captures:
    parser.error('choose one source for Kronos')
  names = [name for name in CONTRACTS if getattr(args, name, None) or getattr(args, name+'_captures', None)]
  if args.recover_ev6 and 'kronos' not in names:
    parser.error('recovery requires Kronos')
  if not names:
    parser.error('at least one verified teacher required')
  clips = scenes.panel(args.dataset, json.loads(args.panel.read_text(encoding='utf8')))
  args.output.mkdir(mode=0o700, parents=True, exist_ok=False)
  with tempfile.TemporaryDirectory(dir=args.output) as tmp:
    folder = Path(tmp)
    for name in names:
      recover = args.recover_ev6 and name == 'kronos'
      if archive := getattr(args, name+'_captures', None):
        from .fusion_replay import import_capture
        for i, clip in enumerate(clips):
          import_capture(clip, name, archive/f'{i}.json', folder/f'{name}-{i}.npz', recover_ev6=recover)
      else:
        collect(clips, folder, name, *getattr(args, name), recover_ev6=recover)
    base(clips, folder, args.onnx)
    finish(args.onnx, clips, folder, names, args.output, recover_ev6=args.recover_ev6)


if __name__ == '__main__':
  main()
