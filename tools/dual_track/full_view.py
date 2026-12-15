"""Offline two-camera input comparison on private Training Studio segment snapshots."""
import argparse
from bisect import bisect_right
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import subprocess

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS, SHAPE, replay_inputs, road_context


def verify(folder):
  manifest = json.loads((folder / 'complete.json').read_text())
  if manifest.get('policy') != 'alpamayo-n16-driving-v1' or manifest.get('consent_revision') != 1:
    raise ValueError("unknown collection policy")
  files = {row['filename']: row for row in manifest['files']}
  for name in ('rlog.zst', 'fcamera.hevc', 'ecamera.hevc'):
    path = folder / name
    with path.open('rb') as stream:
      if path.stat().st_size != files[name]['size'] or hashlib.file_digest(stream, 'sha256').hexdigest() != files[name]['sha256']:
        raise ValueError("segment digest mismatch")
  return manifest['route_group']


def events(path):
  import zstandard
  from openpilot.cereal import log
  with path.open('rb') as f, zstandard.ZstdDecompressor().stream_reader(f) as reader:
    data = reader.read(512 * 1024**2 + 1)
  if len(data) > 512 * 1024**2:
    raise ValueError("oversized segment")
  yield from log.Event.read_multiple_bytes(data)


def latest(records, stamp, ttl, default):
  pos = bisect_right(records, stamp, key=lambda r: r[0]) - 1
  if pos < 0 or stamp - records[pos][0] > ttl:
    return default
  return records[pos][1]


def radar_points(event):
  radar = event.liveTracks
  if not event.valid or any(radar.errors.to_dict().values()):
    return []
  return [(p.dRel, p.yRel, p.vRel, p.aRel) for p in radar.points]


def radar_report(paths):
  totals = Counter()
  for path in paths:
    for event in events(path):
      if event.which() != 'liveTracks':
        continue
      tracks = radar_points(event)
      context = road_context(0., tracks)
      if not np.isfinite(context).all():
        raise ValueError("invalid context")
      totals['messages'] += 1
      totals['with_usable_tracks'] += int(context[6::5].any())
      totals['packed_observations'] += int(context[6::5].sum())
  return dict(totals)


def pairs(stream, *, with_timing=False):
  camera = {'roadEncodeIdx': {}, 'wideRoadEncodeIdx': {}}
  history = defaultdict(list)
  taiwan = False
  for event in stream:
    k, t = event.which(), event.logMonoTime
    if k in camera:
      idx = getattr(event, k)
      if idx.segmentId != len(camera[k]) or idx.frameId in camera[k]:
        raise ValueError("discontinuous HEVC index")
      camera[k][idx.frameId] = (idx.segmentId, idx.timestampEof, event.valid)
    elif k in ('gpsLocationExternal', 'gpsLocation') and event.valid:
      g = getattr(event, k)
      taiwan |= g.hasFix and 21.8 < g.latitude < 25.5 and 120 < g.longitude < 122.1
    elif k == 'liveCalibration':
      cal = event.liveCalibration
      valid = event.valid and str(cal.calStatus) == 'calibrated' and len(cal.rpyCalib) == 3
      history['cal'].append((t, tuple(cal.rpyCalib) if valid else None))
    elif k == 'liveTracks':
      history['tracks'].append((t, radar_points(event)))
    elif k in ('navInstructionCarrot', 'navInstruction'):
      msg = getattr(event, k)
      source = getattr(msg, 'carrotSourceMonoTime', 0) or t
      limit = msg.speedLimit if event.valid and 0 < t and 0 < msg.speedLimit < 45 else 0.
      history[k].append((t, (source, limit)))
  if not taiwan:
    return []
  for records in history.values():
    records.sort(key=lambda r: r[0])
  result = []
  for key, (i, a, ok) in camera['roadEncodeIdx'].items():
    j, b, other = camera['wideRoadEncodeIdx'].get(key, (-1, 0, False))
    stamp = min(a, b)
    if not ok or not other or stamp <= 0 or abs(a-b) > 10_000_000:
      continue
    cal = latest(history['cal'], stamp, 500_000_000, None)
    if cal is not None:
      limit = 0.
      for provider in ('navInstructionCarrot', 'navInstruction'):
        source, value = latest(history[provider], stamp, 1_500_000_000, (0, 0.))
        if value and 0 <= stamp-source <= 1_500_000_000:
          limit = value
          break
      pair = (i, j, cal, abs(a-b), latest(history['tracks'], stamp, 150_000_000, []), limit)
      result.append((*pair, key, stamp) if with_timing else pair)
  return result


def dimensions(path):
  cmd = ['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', str(path)]
  size = tuple(map(int, subprocess.check_output(cmd, timeout=30).strip().split(b',')))
  if size not in SENSORS:
    raise ValueError("unexpected camera resolution")
  return size


def decode(path, size, selected):
  if sorted(set(selected)) != selected:
    raise ValueError("non-monotonic video sequence")
  select = '+'.join(f'eq(n\\,{i})' for i in selected)
  cmd = ['ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-threads', '3', '-i', str(path), '-vf', 'select=' + select,
         '-vsync', '0', '-frames:v', str(len(selected)), '-pix_fmt', 'nv12', '-f', 'rawvideo', '-']
  raw = subprocess.check_output(cmd, timeout=120)
  return np.frombuffer(raw, np.uint8).reshape(len(selected), size[0]*size[1]*3//2)


def evaluate(folders, count, device, per_route, fidx, model=None):
  totals, routes = Counter(), Counter()
  clipped = []
  # Probe contract only. No model is loaded and no outputs enter a driving process.
  specs = {'new_img': (SHAPE, 'uint8', device), 'fidx': ((1,), 'float32', device), 'speed_limit': ((1, 162), 'float32', device)}
  metadata = {'view': 'foveated'}
  if model is not None:
    from openpilot.sunnypilot.modeld_v2.helpers import read_parts
    _, extras = read_parts(str(model))
    specs, metadata = extras.get('input_specs', {}), extras.get('metadata', {}).get('metadata', {})
    replay_inputs(metadata, specs, np.zeros(SHAPE, np.uint8), fidx=fidx)
  for folder in folders:
    group = json.loads((folder / 'complete.json').read_text())['route_group']
    if per_route and routes[group] >= per_route:
      continue
    verify(folder)
    good = pairs(events(folder / 'rlog.zst'))
    if not good:
      totals['excluded_segments'] += 1
      continue
    subset = [good[i] for i in np.linspace(0, len(good)-1, min(count, len(good)), dtype=int)]
    front, extra = folder / 'fcamera.hevc', folder / 'ecamera.hevc'
    size = dimensions(front)
    if size != dimensions(extra):
      raise ValueError("inconsistent cameras")
    frames = decode(front, size, [s[0] for s in subset])
    wide = decode(extra, size, [s[1] for s in subset])
    for (_, _, rpy, skew, tracks, limit), a, b in zip(subset, frames, wide, strict=True):
      stock = CameraWarp(size, rpy, expanded=False)
      normal = stock(a, b)
      new = CameraWarp(size, rpy, device=device)
      images = new(a, b)
      if device != 'NP' and not np.array_equal(images, CameraWarp(size, rpy)(a, b)):
        raise ValueError("accelerator pixel mismatch")
      if normal.shape != (2, 6, 128, 256):
        raise ValueError("unexpected baseline")
      packet = replay_inputs(metadata, specs, images, fidx=fidx, points=tracks, limit_ms=limit)
      if 'speed_limit' in packet:
        context = packet['speed_limit'].ravel()
        totals['with_tracks'] += int(context[6::5].any())
        totals['with_limit'] += int(context[0] > 0)
      # Report unique sampled Y pixels, excluding the repeated pixels at clipped edges.
      for cam, name in enumerate(('road', 'wide')):
        old = np.unique(stock.indices[cam][:4]).size
        fresh = np.unique(new.indices[cam][:4]).size
        totals[name + '_unique_y_gain'] += fresh / old
      totals['max_skew_us'] = max(totals['max_skew_us'], skew / 1000)
      totals['pairs'] += 1
      totals[f'width_{size[0]}'] += 1
      clipped.append(new.clipped)
    totals['eligible_pairs'] += len(good)
    routes[group] += 1
  if not clipped:
    raise ValueError("no calibrated synchronized Taiwan samples")
  for name in ('road_unique_y_gain', 'wide_unique_y_gain'):
    totals[name] /= len(clipped)
  return dict(totals, segments=sum(routes.values()), routes=len(routes), backend=device, fidx=fidx if 'fidx' in specs else None,
              contract='native_header' if model else 'reference',
              mean_edge_clamp_fraction=np.mean(clipped, axis=0).tolist(), model_executed=False)


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('dataset', type=Path)
  parser.add_argument('--samples', type=int, default=8, choices=range(1, 33), metavar='1..32')
  parser.add_argument('--per-route', type=int, default=1, help='maximum segments per route, 0 for all')
  parser.add_argument('--device', choices=('NP', 'CUDA', 'AMD', 'QCOM'), default='NP')
  parser.add_argument('--fidx', type=int, choices=range(1, 7), default=3)
  parser.add_argument('--model', type=Path, help='validate native input metadata only')
  parser.add_argument('--radar-log', type=Path, action='append', default=[], help='separate radar-only rlog, never joined to images')
  args = parser.parse_args()
  dirs = sorted(path.parent for path in args.dataset.glob('*/complete.json'))
  report = evaluate(dirs, args.samples, args.device, args.per_route, args.fidx, args.model)
  if args.radar_log:
    report['radar_only'] = [radar_report([path]) for path in args.radar_log]
  print(json.dumps(report, indent=2))
