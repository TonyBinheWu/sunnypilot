"""ETCW Driving Full View TW. Offline only, original model dimensions and weights."""
import argparse
from collections import Counter
from contextlib import contextmanager
from functools import partial
import json
from pathlib import Path
import subprocess

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, _offroad
from openpilot.sunnypilot.modeld_v2.tw_view import CENTER, dual_view, periphery, side_view
from ..full_view import dimensions, events, pairs, verify
from . import MODEL
from .decoder import verify_base

NAME = 'ETCW Driving Full View TW'
IMAGE = (2, 6, 128, 256)
WARMUP = 132  # longest ETCW queue, in consecutive model frames


def window(good, count):
  """One centered continuous window. Never feed sparsely sampled images into a recurrent model."""
  start, best, length = 0, 0, 0
  for i, item in enumerate(good):
    if i:
      prev = good[i-1]
      if (any(item[k] != prev[k]+1 for k in (0, 1, 6)) or not 30_000_000 <= item[7]-prev[7] <= 70_000_000):
        start = i
    if i+1-start > length:
      best, length = start, i+1-start
  if length < count:
    return []
  pos = best + (length-count)//2
  return good[pos:pos+count]


@contextmanager
def stream(path, size, start, count):
  # Bound memory also on C3X. Skip by decoded frame index, never by approximate seek time.
  n = size[0]*size[1]*3//2
  cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '2', '-i', str(path),
         '-vf', f'trim=start_frame={start}:end_frame={start+count}', '-vsync', '0', '-frames:v', str(count),
         '-pix_fmt', 'nv12', '-f', 'rawvideo', '-']
  with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
    def read():
      data = proc.stdout.read(n)
      if len(data) != n:
        raise ValueError('short video sequence')
      return np.frombuffer(data, np.uint8)
    try:
      yield read
      if proc.stdout.read(1) or proc.wait(timeout=20):
        raise ValueError('video decode failed')
    finally:
      if proc.poll() is None:
        proc.kill()


def artifact(path):
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts
  from .decoder import decode, reference
  verify_base(path)
  parts, extras = read_parts(str(path))
  header, data = parts['run']
  specs = extras['input_specs']
  if (specs['new_img'] != (IMAGE, 'uint8', 'AMD') or specs['state_img_q'][0] != (2, 5, *IMAGE[1:]) or
      any(c['target']['arch'] != 'gfx1200' for c in header['calls'] if c['kind'] == 'program')):
    raise ValueError('incompatible ETCW model')
  # Verify the decoder against a stored packet, without claiming a new prediction.
  ref = header['check']['outputs'][0]
  packet = np.frombuffer(data[slice(*ref['data'])], np.dtype(ref['dtype'])).reshape(ref['shape'])
  stock, test = reference(packet), decode(packet)
  if stock.keys() != test.keys() or any(not np.allclose(v, test[k], rtol=1e-5, atol=1e-6) for k, v in stock.items()):
    raise ValueError('ETCW reference decoder mismatch')
  return len(test)


# Fixed throughout each replay, including all history frames. These rows
# start above the nominal ETCW horizons (47.6 road and 151.8 wide).
STOCK_FROM = (40, 144)


def approach_view(rpy, foveated, size, wide, sx, sy):
  """Offline TW variant retaining ETCW's full-width lower rays before NV12 packing."""
  if foveated:
    from openpilot.common.transformations.camera import DEVICE_CAMERAS
    from openpilot.common.transformations.model import get_warp_matrix
    from openpilot.sunnypilot.modeld_v2.foveation import SENSORS, etcw_grid
    dc = DEVICE_CAMERAS[SENSORS[size]]
    camera = dc.ecam if wide else dc.fcam
    matrix = get_warp_matrix(np.asarray(rpy, np.float32), camera.intrinsics, wide).astype(np.float32)
    x, y = etcw_grid(size[0], wide)
    a, b, z = (row[0]*x + row[1]*y + row[2] for row in matrix)
    if np.any(z <= 0):
      raise ValueError('invalid foveated projection')
    tx, ty = a/z, b/z
  else:
    tx, ty = dual_view(size, wide, sx, sy)
  # Fade ray displacement, never blend sampled pixels or previous images.
  t = np.clip(1. - np.arange(sx.shape[0], dtype=np.float32)[:, None] / STOCK_FROM[wide], 0., 1.)
  weight = t*t*(3. - 2.*t)
  return sx + weight*(tx-sx), sy + weight*(ty-sy)


def views(size, rpy, device, fraction=1., *, sides_only=False, dual=False, etcw2144=False, stock_lower=False):
  base = CameraWarp(size, rpy, expanded=False, device=device)
  if sum((sides_only, dual, etcw2144)) > 1:
    raise ValueError('select one camera profile')
  remap = dual_view if dual else side_view if sides_only else partial(periphery, fraction=fraction)
  if stock_lower:
    if not (dual or etcw2144):
      raise ValueError('stock lower rows require TW Dual or 2144')
    remap = partial(approach_view, rpy, etcw2144)
    tw = CameraWarp(size, rpy, expanded=False, device=device, periphery=remap)
  else:
    tw = CameraWarp(size, rpy, expanded=False, device=device, periphery=None if etcw2144 else remap, etcw2144=etcw2144)
  if tw.shape != IMAGE or base.shape != IMAGE:
    raise ValueError('unexpected ETCW image layout')
  metrics = {}
  y, x = CENTER
  for i, key in enumerate(('road', 'wide')):
    a, b = base.indices[i], tw.indices[i]
    if not np.array_equal(a[:, y, x], b[:, y, x]):
      raise ValueError('central rays changed')
    start = STOCK_FROM[i] // 2
    changed = np.count_nonzero(a[:, start:] != b[:, start:])
    if stock_lower and changed:
      raise ValueError('ETCW lower rays changed')
    metrics[key+'_lower_changed_fraction'] = changed / a[:, start:].size
    # Pixel spans are a geometric metric, not a recognition or accuracy score.
    for axis, fn in [('x', lambda z: z % size[0]), ('y', lambda z: z // size[0])]:
      metrics[f'{key}_{axis}_span_ratio'] = float((np.ptp(fn(b[:4])) + 1) / (np.ptp(fn(a[:4])) + 1))
    metrics[key+'_clamp'] = tw.clipped[i]
    metrics[key+'_stock_clamp'] = base.clipped[i]
  if sides_only and not np.array_equal(base.indices[0], tw.indices[0]):
    raise ValueError('road view changed')
  return (base, tw), metrics


def sample(warp, road, wide):
  out = warp(road, wide)
  if warp.device != 'NP':
    for i, frame in enumerate((road, wide)):
      if not np.array_equal(out[i], frame[warp.indices[i]]):
        raise ValueError('GPU pixel mismatch')
  return out


def evaluate(folders, model, device='NP', count=32, engine=None, per_route=1, fraction=1., *, sides_only=False, dual=False, etcw2144=False,
             stock_lower=False):
  if not 1 <= count <= 1200-WARMUP or per_route < 0:
    raise ValueError('invalid replay limits')
  _offroad()
  heads = artifact(model)
  totals, routes, metrics = Counter(), Counter(), Counter()
  deltas = []
  for folder in folders:
    group = json.loads((folder / 'complete.json').read_text())['route_group']
    if per_route and routes[group] >= per_route:
      continue
    if verify(folder) != group:
      raise ValueError('route changed')
    good = pairs(events(folder/'rlog.zst'), with_timing=True)
    selected = window(good, WARMUP+count)
    if not selected:
      totals['excluded_segments'] += 1
      continue
    front, extra = folder/'fcamera.hevc', folder/'ecamera.hevc'
    size = dimensions(front)
    if size != dimensions(extra):
      raise ValueError('inconsistent cameras')
    if engine is not None:
      engine.reset()
    previous = None
    with stream(front, size, selected[0][0], len(selected)) as read_a, stream(extra, size, selected[0][1], len(selected)) as read_b:
      for n, row in enumerate(selected):
        _offroad()
        rpy = row[2]
        if previous != rpy:
          warps, stats = views(size, rpy, device, fraction, sides_only=sides_only, dual=dual, etcw2144=etcw2144, stock_lower=stock_lower)
          previous = rpy
        a, b = read_a(), read_b()
        stock, test = (sample(warp, a, b) for warp in warps)
        metrics.update(stats)
        totals['max_skew_us'] = max(totals['max_skew_us'], row[3]/1000)
        totals['pairs'] += 1
        totals[f'width_{size[0]}'] += 1
        if engine is not None:
          delta = engine.compare(stock, test)
          if n >= WARMUP:
            deltas.append(delta)
    routes[group] += 1
    totals['eligible_pairs'] += len(good)
  if not routes:
    raise ValueError('no continuous synchronized Taiwan clips')
  report = dict(totals, experiment=NAME, base=MODEL, segments=sum(routes.values()), routes=len(routes),
                warp_device=device, sides_only=sides_only, dual=dual, etcw2144=etcw2144, edge_fraction=None if dual or etcw2144 else .25 if sides_only else fraction,
                stock_lower=stock_lower, image_shape=IMAGE, reference_heads=heads, model_executed=bool(deltas),
                mean={k: v/totals['pairs'] for k, v in metrics.items()})
  if deltas:
    report.update(scored_pairs=len(deltas), inference_device=engine.backend, warmup_per_segment=WARMUP,
                  mean_absolute_delta=dict(zip(engine.metrics, np.mean(deltas, axis=0).tolist(), strict=True)),
                  max_absolute_delta=dict(zip(engine.metrics, np.max(deltas, axis=0).tolist(), strict=True)),
                  p95_absolute_delta=dict(zip(engine.metrics, np.percentile(deltas, 95, axis=0).tolist(), strict=True)))
  return report


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('dataset', type=Path)
  parser.add_argument('--model', type=Path, required=True)
  parser.add_argument('--samples', type=int, default=32, help='consecutive pairs after 132 warmup frames')
  parser.add_argument('--per-route', type=int, default=1, help='segments per route, 0 for all')
  parser.add_argument('--device', choices=('NP', 'CUDA', 'QCOM', 'AMD'), default='NP', help='camera sampling backend')
  parser.add_argument('--stock-lower', action='store_true', help='compare TW with stock lower input rays for the full sequence')
  sampling = parser.add_mutually_exclusive_group()
  sampling.add_argument('--etcw2144', action='store_true', help='use the ETCW Foveated TW 2144 profile')
  sampling.add_argument('--dual', action='store_true', help='use the TW Dual camera profile')
  sampling.add_argument('--sides-only', action='store_true', help='expand wide horizontal edges only at 25%% displacement')
  sampling.add_argument('--edge-fraction', type=float, default=1., help='0 for identical-input control, 1 for full peripheral shift')
  mode = parser.add_mutually_exclusive_group()
  mode.add_argument('--onnx', type=Path, help='same-checkpoint desktop inference using ONNX Runtime CUDA')
  mode.add_argument('--infer-rx9060', action='store_true', help='also run both histories on an idle, qualified Chestnut')
  args = parser.parse_args()
  if args.stock_lower and not (args.dual or args.etcw2144):
    parser.error('--stock-lower requires --dual or --etcw2144')
  if not 0 <= args.edge_fraction <= 1:
    parser.error('edge fraction must be between 0 and 1')
  runner = None
  if args.onnx:
    if args.device != 'NP':
      parser.error('use NP sampling to keep the CUDA context exclusive to ONNX Runtime')
    from .paired import PairedONNX
    runner = PairedONNX(args.model, args.onnx)
  elif args.infer_rx9060:
    if args.device != 'NP':
      parser.error('use NP sampling with the isolated AMD model runtime')
    from .paired import PairedETCW
    runner = PairedETCW(args.model)
  elif args.device == 'AMD':
    # Select the guarded USB backend before metadata inspection imports tinygrad.
    from openpilot.sunnypilot.modeld_v2.foveation import _chestnut
    _offroad()
    _chestnut().check()
  folders = sorted(p.parent for p in args.dataset.glob('*/complete.json'))
  report = evaluate(folders, args.model, args.device, args.samples, runner, args.per_route, args.edge_fraction, sides_only=args.sides_only, dual=args.dual,
                    etcw2144=args.etcw2144, stock_lower=args.stock_lower)
  print(json.dumps(report, indent=2, allow_nan=False))
