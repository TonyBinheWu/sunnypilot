"""Offline teacher capture. A fixed, private camera sequence in, predictions out, no publishers or parameter writes."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

from openpilot.common import device_inference, sunny_models
from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, _chestnut, _offroad, road_context
from . import fusion, native_view, scenes
from .paired import Paired

N = scenes.WARMUP + scenes.COUNT
FRAME = np.dtype([('image', 'u1', (2, 6, 128, 256)), ('light', 'u1', (1, 6, 128, 256)),
                  ('context', '<f4', (1, 162)), ('stamp', '<i8'), ('delay', '<f4')])
NAMES = ('kronos', 'fidx')


def sequence(clip, *, recover_ev6=False):
  segment, route, _, _, first = clip
  if scenes.verify(segment) != route:
    raise ValueError('recording changed')
  delay = scenes.vehicle_long_time(scenes.events(segment/'rlog.zst'))
  data = np.zeros(N, dtype=FRAME)
  last = None
  for i, size, pair, road, wide in native_view.video(segment, route, first, recover_ev6=recover_ev6):
    if pair[2] != last:
      last = pair[2]
      stock = CameraWarp(size, last, expanded=False)
      index = fusion.road_light(size, last)
    data[i] = (stock(road, wide), road[index][None], road_context(pair[5], pair[4])[None], pair[7], delay)
  validate(data)
  return data


def validate(data):
  if data.dtype != FRAME or data.shape != (N,):
    raise ValueError('unexpected sequence')
  delta = np.diff(data['stamp'])
  if (data['stamp'][0] <= 0 or np.any((delta < 30_000_000) | (delta > 70_000_000)) or
      not 0 < data['delay'][0] < 5 or not (data['delay'] == data['delay'][0]).all() or
      not np.isfinite(data['context']).all()):
    raise ValueError('invalid timeline or inputs')


def sha(name):
  return sunny_models.catalog()[fusion.CONTRACTS[name][0]]['sha256']


def inputs(frame, name):
  common = Paired.fixed_inputs()
  common['action_t'][0, 1] = frame['delay']
  common['new_img'] = frame['image']
  if name == 'kronos':
    return dict(common, light_img=frame['light'], speed_limit=frame['context'])
  if name == 'fidx':
    return dict(common, fidx=np.array([[3.]], dtype=np.float32))
  raise ValueError('unknown teacher')


def identity(data):
  return hashlib.sha256(memoryview(data).cast('B')).hexdigest()


def verified_actions(data, name, record):
  values = np.asarray(record['actions'], dtype=np.float32)
  if (record['teacher'] != name or record['model'] != sha(name) or record['sequence'] != identity(data)
      or record['frames'] != N or record['anchor'] != (3 if name == 'fidx' else None)
      or values.shape != (scenes.COUNT, 2) or not np.isfinite(values).all()):
    raise ValueError('teacher result mismatch')
  return values


def import_capture(clip, name, path, dest, *, recover_ev6=False):
  fusion.desktop()
  data = sequence(clip, recover_ev6=recover_ev6)
  record = json.loads(path.read_text(encoding='utf8'))
  values = verified_actions(data, name, record)
  counts = [int(data['context'][:, 0, 1].sum()), int(data['context'][:, 0, 6::5].any(axis=1).sum())]
  if name == 'fidx':
    counts = [0, 0]
  with dest.open('xb') as file:
    np.savez(file, actions=values, counts=counts)


class Parked:
  def __init__(self, name, *, model_path=None):
    if not device_inference.PHYSICAL or (name == 'fidx' and not device_inference.C4):
      raise RuntimeError('requires parked hardware')
    from openpilot.common.params import Params
    from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked
    self.params = Params()
    self.mode = parking_mode(self.params)
    self.parked = strictly_parked
    self.guard = None
    self.check(wait=True)
    self.name = name
    path = sunny_models.model_file(fusion.CONTRACTS[name][0]) if model_path is None else Path(model_path)
    if path.is_symlink() or not path.is_file():
      raise ValueError('verified model file required')
    runtime = sunny_models.runtime().resolve()
    if ('tinygrad' in sys.modules or not (runtime/'tinygrad/__init__.py').is_file() or
        sunny_models.digest(path) != sha(name)):
      raise ValueError('requires installed verified model and fresh runtime')
    sys.path.insert(0, str(runtime))
    self.backend = 'AMD' if name == 'fidx' else 'QCOM'
    self.check()
    if self.backend == 'AMD':
      self.guard = _chestnut()
    else:
      os.environ.update(DEV='QCOM', GMMU='0', JIT_BATCH_SIZE='0')
    import tinygrad
    if not Path(tinygrad.__file__).resolve().is_relative_to(runtime):
      raise RuntimeError('unexpected runtime')
    self.tensor = tinygrad.Tensor
    self.device = tinygrad.Device[self.backend]
    from openpilot.sunnypilot.modeld_v2.helpers import load_model, patch_fetch_fw
    patch_fetch_fw()
    self.check()
    self.model = load_model(str(path), verify=True)
    # The cold load can span multiple observer cycles. Require a fresh parked
    # observation before allocating replay buffers or processing any frames.
    self.check(wait=True)

  def check(self, wait=False):
    _offroad()
    if (not self.mode or not self.parked(self.params, self.mode, wait=wait) or
        any(self.params.get_bool(k) for k in ('UsbGpuActive', 'UsbGpuLoading'))):
      raise RuntimeError('parked session unavailable or GPU busy')
    if self.guard is not None:
      self.guard.check()
      if self.device.error_state.host.view(fmt='q')[0]:
        raise RuntimeError('GPU fault')

  def run(self, data, *, audit=False):
    validate(data)
    if audit and self.name != 'kronos':
      raise ValueError('audit requires Kronos')
    fields = {'all': slice(None), 'scene': slice(0, 917), 'plan': slice(917, 1907), 'leads': slice(1907, 2054),
              'desire': slice(2054, 2062), 'action': slice(2062, 2066), 'hidden': slice(2066, 2578)}
    fingerprints = {key: hashlib.sha256() for key in fields} if audit else {}
    self.check()
    def upload(arr):
      return self.tensor(arr, device=self.backend).realize()
    buffers = [{k: upload(np.zeros(shape, dtype=dtype)) for k, (shape, dtype, _) in self.model['output_specs'].items()}
               for _ in range(2)]
    actions = []
    for i, frame in enumerate(data):
      start = time.monotonic()
      self.check()
      previous, output = buffers
      states = {k.removeprefix('next_'): v for k, v in previous.items() if k.startswith('next_')}
      current = {k: upload(v) for k, v in inputs(frame, self.name).items()}
      self.model['run'](**states, **current, output_buffers=output)
      packet = output['outputs'].numpy()
      self.check()
      if not np.isfinite(packet).all():
        raise ValueError('non-finite output')
      if audit:
        if packet.shape != (1, 2580) or not np.array_equal(current['speed_limit'].numpy(), frame['context']):
          raise ValueError('Kronos GPU input or output mismatch')
        for name, digest in fingerprints.items():
          digest.update(packet[0, fields[name]].tobytes())
      if i >= scenes.WARMUP:
        actions.append(packet[0, fusion.SLICES['action']][:2].tolist())
      buffers.reverse()
      time.sleep(max(0., .05-(time.monotonic()-start)))
    self.check()
    result = {'teacher': self.name, 'sequence': identity(data), 'frames': N, 'model': sha(self.name),
              'anchor': 3 if self.name == 'fidx' else None, 'actions': actions}
    if audit:
      result['output_hashes'] = {name: digest.hexdigest() for name, digest in fingerprints.items()}
    return result


@contextmanager
def masked_radar(data):
  context = data['context'][:, :, 2:]
  original = context.copy()
  try:
    context.fill(0)
    yield
  finally:
    context[:] = original


def paired_capture(runner, data, *, audit=False):
  # Keep camera, timing, navigation limit and recurrent warmup identical.
  # Each run() creates new history buffers. Always restore the original input.
  if runner.name != 'kronos':
    raise ValueError('only Kronos has a radar input')
  validate(data)
  context = data['context'][:, :, 2:]
  if not data.flags.writeable or not context[:, :, 4::5].any():
    raise ValueError('paired replay requires radar data in a private buffer')
  result = runner.run(data, audit=audit)
  with masked_radar(data):
    result['without_radar'] = runner.run(data, audit=audit)
  runner.check()
  return result


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--output', type=Path, required=True)
  sub = parser.add_subparsers(dest='mode', required=True)
  export = sub.add_parser('prepare')
  export.add_argument('--recover-ev6', action='store_true', help='archived EV6 only, requires empty native stream')
  export.add_argument('dataset', type=Path)
  export.add_argument('panel', type=Path)
  replay = sub.add_parser('capture')
  replay.add_argument('teacher', choices=NAMES)
  replay.add_argument('sequence', type=Path)
  replay.add_argument('--model-path', type=Path, help='temporary model file, same catalog checksum required')
  replay.add_argument('--audit', action='store_true', help='verify every Kronos context on the GPU and hash all outputs')
  replay.add_argument('--paired', action='store_true', help='repeat Kronos with radar masked')
  args = parser.parse_args()
  if args.mode == 'prepare':
    fusion.desktop()
    clips = scenes.panel(args.dataset, json.loads(args.panel.read_text()))
    args.output.mkdir(parents=True, mode=0o700, exist_ok=False)
    for i, clip in enumerate(clips):
      packet = sequence(clip, recover_ev6=args.recover_ev6)
      with (args.output/f'{i}.bin').open('xb') as f:
        packet.tofile(f)
  else:
    with args.sequence.open('rb') as f:
      data = np.fromfile(f, dtype=FRAME, count=N)
      if f.read(1):
        raise ValueError('oversize sequence')
    validate(data)
    if (args.paired or args.audit) and args.teacher != 'kronos':
      parser.error('paired capture requires kronos')
    runner = Parked(args.teacher, model_path=args.model_path)
    result = paired_capture(runner, data, audit=args.audit) if args.paired else runner.run(data, audit=args.audit)
    runner.check()
    with args.output.open('x') as f:
      json.dump(result, f, allow_nan=False)


if __name__ == '__main__':
  main()
