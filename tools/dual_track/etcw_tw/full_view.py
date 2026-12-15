"""ETCW Driving Full View TW. Offline only, original model dimensions and weights."""
import argparse
from collections import Counter
from contextlib import contextmanager
from functools import partial
import json
from pathlib import Path
import subprocess

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, PROFILES, _offroad
from ..full_view import dimensions, events, pairs, verify
from . import MODEL
from .decoder import verify_base

NAME = 'ETCW Driving Full View TW'
IMAGE = (2, 6, 128, 256)
WARMUP = 132  # longest ETCW queue, in consecutive model frames
# Preserve the stock pixels around the horizon. Slices index packed 2x2 cells.
CENTER = (slice(16, 88), slice(64, 192))


def periphery(size, wide, sx, sy, *, fraction=1.):
  """Stretch only peripheral pixels. Do not extrapolate past a sensor edge."""
  if not 0 <= fraction <= 1:
    raise ValueError("invalid edge fraction")
  w, h = size
  side, up, down, _ = PROFILES[w][wide]
  fx, cy = (455., 151.8) if wide else (910., 47.6)
  # Limit both by the target field and by the calibrated margins in the actual frame.
  left, top, bottom = fx * np.tan(np.radians([side, up, down]))

  def spread(coord, length, lo, hi, before, after):
    n = coord.shape[1]
    axis = np.arange(n, dtype=np.float32)
    # Global offsets preserve monotonicity and do not bend lines along the other axis.
    scale = np.median(coord[:, -1] - coord[:, 0]) / (n-1)
    if scale <= 0 or not np.isfinite(coord).all():
      raise ValueError('invalid camera projection')
    start = fraction * min(max(0., before) * scale, max(0., coord[:, 0].min()-1))
    end = fraction * min(max(0., after) * scale, max(0., length-2-coord[:, -1].max()))
    return coord - start * np.maximum(0., (lo-axis)/lo)**2 + end * np.maximum(0., (axis-hi)/(n-1-hi))**2

  y, x = CENTER
  return (spread(sx, w, 2*x.start, 2*x.stop-1, left-256, left-255),
          spread(sy.T, h, 2*y.start, 2*y.stop-1, top-cy, bottom-(255-cy)).T)


def side_view(size, wide, sx, sy):
  """Leave all telephoto and vertical geometry unchanged. Expand only peripheral wide columns."""
  if not wide:
    return sx, sy
  x, _ = periphery(size, wide, sx, sy, fraction=.25)
  return x, sy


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


def views(size, rpy, device, fraction=1., *, sides_only=False):
  base = CameraWarp(size, rpy, expanded=False, device=device)
  remap = side_view if sides_only else partial(periphery, fraction=fraction)
  tw = CameraWarp(size, rpy, expanded=False, device=device, periphery=remap)
  if tw.shape != IMAGE or base.shape != IMAGE:
    raise ValueError('unexpected ETCW image layout')
  metrics = {}
  y, x = CENTER
  for i, key in enumerate(('road', 'wide')):
    a, b = base.indices[i], tw.indices[i]
    if not np.array_equal(a[:, y, x], b[:, y, x]):
      raise ValueError('central rays changed')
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


def evaluate(folders, model, device='NP', count=32, engine=None, per_route=1, fraction=1., *, sides_only=False):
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
          warps, stats = views(size, rpy, device, fraction, sides_only=sides_only)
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
                warp_device=device, sides_only=sides_only, edge_fraction=.25 if sides_only else fraction,
                image_shape=IMAGE, reference_heads=heads, model_executed=bool(deltas),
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
  sampling = parser.add_mutually_exclusive_group()
  sampling.add_argument('--sides-only', action='store_true', help='expand wide horizontal edges only at 25% displacement')
  sampling.add_argument('--edge-fraction', type=float, default=1., help='0 for identical-input control, 1 for full peripheral shift')
  mode = parser.add_mutually_exclusive_group()
  mode.add_argument('--onnx', type=Path, help='same-checkpoint desktop inference using ONNX Runtime CUDA')
  mode.add_argument('--infer-rx9060', action='store_true', help='also run both histories on an idle, qualified Chestnut')
  args = parser.parse_args()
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
  report = evaluate(folders, args.model, args.device, args.samples, runner, args.per_route, args.edge_fraction, sides_only=args.sides_only)
  print(json.dumps(report, indent=2, allow_nan=False))
