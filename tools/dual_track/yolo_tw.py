"""GPU-first offline replay. No device discovery, camera, publisher or actuator."""
import argparse
from collections import Counter
import json
from pathlib import Path
import time

from openpilot.selfdrive.modeld.yolo_tw_shadow import COST_MARGIN, MS, ReplayRouter, Shadow, annotate


def overlay(image, record, lens='road'):
  import cv2
  out = image.copy()
  h, w = out.shape[:2]
  tracks = {idx: item for item in record.get('ground_estimates', []) for idx in item['observations']}
  for idx, obs in enumerate(record.get('observations', [])):
    if obs.get('lens', 'road') != lens:
      continue
    x, y, a, b = obs['box']
    left, top = max(0, int(x*w)), max(0, int(y*h))
    label = obs.get('trend', obs['kind']) + ' ' + obs.get('lamp', '')
    if idx in tracks:
      label = f"#{tracks[idx]['id']} " + label
    color = (40, 205, 255) if 'trend' in obs else (205, 225, 80)
    cv2.rectangle(out, (left, top), (int((x+a)*w), int((y+b)*h)), color, 2)
    cv2.putText(out, label, (left, max(18, top-5)), cv2.FONT_HERSHEY_SIMPLEX, .5, color, 1, cv2.LINE_AA)
  cv2.putText(out, 'SHADOW / IMAGE ONLY', (8, h-12), cv2.FONT_HERSHEY_SIMPLEX, .55, (255, 255, 255), 2)
  return out


def longitudinal_summary(records):
  """Compare recorded planner targets by observation, without generating a target."""
  from math import isfinite
  groups = {}
  for row in records:
    if 'recorded_a_target' not in row or 'road' not in row.get('cost_ms', {}):
      continue
    accel = row['recorded_a_target']
    if not isfinite(accel):
      continue
    tags = {item['trend'] for item in row['observations'] if 'trend' in item}
    for tag in tags or {'no_trend'}:
      group = groups.setdefault(tag, dict(samples=0, negative=0, mean_mps2=0.))
      group['samples'] += 1
      group['negative'] += int(accel < 0)
      group['mean_mps2'] += (accel - group['mean_mps2']) / group['samples']
  return groups


def replay(source, output, construction, wide=False, rig_path=None):
  if Path('/TICI').exists():
    raise RuntimeError('desktop replay only')
  from tinygrad import Device, Tensor
  if Device.DEFAULT != 'CUDA':
    raise RuntimeError('desktop replay requires CUDA')
  import numpy as np
  import cv2
  from openpilot.selfdrive.modeld.yolo_tw_gpu import build
  if rig_path:
    from tools.dual_track.c4_fusion import Tracks, fuse
    rig = json.loads(rig_path.read_text(encoding='utf8'))
    tracks = Tracks()
  paths = sorted(source.glob('*.npz'))
  if not paths:
    raise ValueError('no recordings')
  output.mkdir(parents=True, exist_ok=False)
  stats, times, events = Counter(), {}, Counter()
  shadow = resident = None
  initial_budgets = {}

  def upload():
    resident._buffer().copyin(memoryview(np.ascontiguousarray(frames)).cast('B'))
    Device[Device.DEFAULT].synchronize()
    return resident

  with (output / 'shadow.jsonl').open('x', encoding='utf8') as log:
    for path in paths:
      with np.load(path, allow_pickle=False) as sample:
        frames = sample['nv12']
        frame, eof, published, deadline = (int(sample[k]) for k in ('frame', 'eof', 'published', 'deadline'))
        calibration = str(sample['calibration'].item())
        if frames.ndim != 3 or frames.shape[0] != 2 or frames.dtype != np.uint8 or frames.shape[1] % 3 or frames.shape[2] % 2:
          raise ValueError('require two packed NV12 cameras')
        connected = 'gpu_connected' not in sample or sample['gpu_connected'].item() is True
        if shadow is None:
          shape = frames.shape
          _, rows, w = shape
          h = rows * 2 // 3

          def create_gpu():
            nonlocal resident
            heads = {'road': build(w, h, w, h, h//2)}
            if wide:
              heads['wide'] = build(w, h, w, h, h//2, wide=True)
            if construction:
              heads['construction'] = build(w, h, w, h, h//2, construction=True)
            # Reuse the replay allocation and warm the transfer path separately.
            # The parked owner interface already receives a resident tensor.
            resident = Tensor(np.zeros((2, rows*w), dtype=np.uint8)).realize()
            # Compile all graphs before measuring. Back-to-back calls to a
            # single graph hide cache churn and idle-to-active launch costs.
            annotate([], None, [])
            upload()
            for detect in heads.values():
              for _ in range(3):
                detect(resident)
            budgets = {}
            for _ in range(7):
              time.sleep(.1)
              start = time.perf_counter_ns()
              upload()
              copy_ms = (time.perf_counter_ns()-start)/MS
              budgets['upload'] = max(budgets.get('upload', 0), copy_ms*COST_MARGIN)
              for name, detect in heads.items():
                start = time.perf_counter_ns()
                detect(resident)
                cost_ms = (time.perf_counter_ns()-start)/MS
                budgets[name] = max(budgets.get(name, 0), cost_ms*COST_MARGIN)
            initial_budgets.update(budgets)
            return Shadow(heads, budgets)

          shadow = ReplayRouter.start(create_gpu, connected=connected)
        if shape != frames.shape:
          raise ValueError('new recording required after camera layout change')

        image = cv2.cvtColor(frames[0], cv2.COLOR_YUV2BGR_NV12)
        record = shadow.observe(frame=frame, eof=eof, published=published, deadline=deadline, calibration=calibration,
                                upload=upload, image=image, clock=time.perf_counter_ns,
                                primary_ok='primary_ok' not in sample or sample['primary_ok'].item() is True,
                                healthy=connected,
                                cpu_spare='cpu_spare' in sample and sample['cpu_spare'].item() is True,
                                wide_frame=int(sample['wide_frame']) if 'wide_frame' in sample else None,
                                wide_eof=int(sample['wide_eof']) if 'wide_eof' in sample else None)
        if shadow.gpu is None:
          resident = None
        if 'upload_ms' in record:
          times.setdefault('upload', []).append(record['upload_ms'])
        if rig_path:
          fuse(record, sample, rig, tracks, (w, h))
        if record.get('backend') == 'cpu':
          stats['cpu_fallback'] += 1
        if wide and 'cost_ms' in record and 'wide' not in record['cost_ms']:
          stats['wide_deferred'] += 1
        stats[record.get('skip', 'processed')] += 1
        if construction and 'cost_ms' in record and 'construction' not in record['cost_ms']:
          stats['construction_deferred'] += 1
        for name, ms in record.get('cost_ms', {}).items():
          key = 'cpu_road' if record['backend'] == 'cpu' else name
          times.setdefault(key, []).append(ms)
        for item in record.get('observations', []):
          events[item.get('trend', item['kind'])] += 1
        if 'skip' not in record:
          preview = overlay(image, record)
          if 'wide_frame' in record:
            side = cv2.cvtColor(frames[1], cv2.COLOR_YUV2BGR_NV12)
            preview = np.vstack([preview, overlay(side, record, 'wide')])
          if not cv2.imwrite(str(output / f'{frame}.jpg'), preview):
            raise OSError('cannot write preview')
        row = dict(frame=frame, eof=eof, calibration=calibration, primary_ms=(published-eof)/MS)
        row.update(record)
        if 'a_target' in sample and 'road' in record.get('cost_ms', {}):
          row['recorded_a_target'] = float(sample['a_target'])
        log.write(json.dumps(row, allow_nan=False) + '\n')
  with (output / 'shadow.jsonl').open(encoding='utf8') as log:
    comparison = longitudinal_summary(map(json.loads, log))
  return dict(frames=stats, observations=events, recorded_targets=comparison, initial_budgets_ms=initial_budgets,
              p95_ms={k: float(np.percentile(v, 95)) for k, v in times.items() if v})


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('source', type=Path)
  parser.add_argument('output', type=Path)
  parser.add_argument('--construction', action='store_true')
  parser.add_argument('--wide', action='store_true')
  parser.add_argument('--rig', type=Path)
  args = parser.parse_args()
  print(json.dumps(replay(args.source, args.output, args.construction, args.wide, args.rig), indent=2))
