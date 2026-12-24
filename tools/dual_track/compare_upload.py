"""Parked comparison of two ways to give ETCW its pictures: both whole cameras over USB, or the shrunk ones only.

Runs the same recording through the same weights twice as uploaded today (that shows how much the outputs vary by themselves), then once
shrunk on the device. Nothing is published and no setting is changed. Needs a parked car, and Force offroad when the ignition is on.

  python -m tools.dual_track.compare_upload /data/media/0/realdata/<route>--<segment>
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

W, H = 1344, 760
MODES = ('whole', 'again', 'shrunk')


def parked(wait=False):
  from openpilot.common.params import Params
  from openpilot.selfdrive.alpamayo.carrot import strictly_parked
  return strictly_parked(Params(), wait=wait)


def nv12(bgr, stride, rows, size):
  """A decoded picture in the camera's own padded layout."""
  import cv2
  planar = cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420).reshape(-1)
  out = np.zeros(size, np.uint8)
  out[:stride*H].reshape(H, stride)[:, :W] = planar[:W*H].reshape(H, W)
  chroma = out[stride*rows:stride*(rows + H//2)].reshape(H//2, stride)
  chroma[:, 0:W:2] = planar[W*H:W*H*5//4].reshape(H//2, W//2)
  chroma[:, 1:W:2] = planar[W*H*5//4:].reshape(H//2, W//2)
  return out


def calibration(segment):
  import zstandard
  from openpilot.cereal import log
  with open(segment / 'qlog.zst', 'rb') as f:
    data = zstandard.ZstdDecompressor().stream_reader(f).read()
  for event in log.Event.read_multiple_bytes(data):
    if event.which() == 'liveCalibration' and str(event.liveCalibration.calStatus) == 'calibrated':
      return list(event.liveCalibration.rpyCalib)
  raise ValueError('No calibration in this segment')


def prepare(segment, count, folder):
  import cv2
  from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
  stride, rows, uv_rows, _ = get_nv12_info(W, H)
  size = stride * (rows + uv_rows)
  frames = np.lib.format.open_memmap(folder / 'frames.npy', 'w+', np.uint8, (count, 2, size))
  for i, name in enumerate(('fcamera.hevc', 'ecamera.hevc')):
    video = cv2.VideoCapture(str(segment / name))
    for n in range(count):
      ok, bgr = video.read()
      if not ok or bgr.shape != (H, W, 3):
        raise ValueError(f'{name}: picture {n} is missing or has another size')
      frames[n, i] = nv12(bgr, stride, rows, size)
    video.release()
  frames.flush()
  (folder / 'rpy.json').write_text(json.dumps(calibration(segment)))


def child(mode, folder):
  """Owns the external GPU for one run and ends with it."""
  if not parked(wait=True):
    raise RuntimeError('Park first')

  def watch():
    try:
      while parked():
        time.sleep(.04)
    finally:
      os._exit(79)

  threading.Thread(target=watch, daemon=True).start()
  from openpilot.common import sunny_models as library
  from openpilot.common.transformations.camera import DEVICE_CAMERAS
  from openpilot.common.transformations.model import get_warp_matrix
  from openpilot.selfdrive.modeld.sunny_worker import load_engine
  entry = library.catalog()[library.ETCW]
  if mode == 'shrunk':
    entry['camera_view'] = 'stock'  # in this process only
  frames = np.load(folder / 'frames.npy', mmap_mode='r')
  rpy = np.array(json.loads((folder / 'rpy.json').read_text()), np.float32)
  cameras = DEVICE_CAMERAS[('mici', 'os04c10')]
  transforms = {'img': get_warp_matrix(rpy, cameras.fcam.intrinsics, False).astype(np.float32),
                'big_img': get_warp_matrix(rpy, cameras.ecam.intrinsics, True).astype(np.float32)}
  inputs = {'desire_pulse': np.zeros(8, np.float32), 'traffic_convention': np.array([1., 0.], np.float32),
            'action_t': np.array([.3, .4], np.float32)}
  start = time.monotonic()
  engine = load_engine(library.ETCW, W, H)
  loaded = time.monotonic() - start

  def step(n):
    pair = {'img': np.array(frames[n, 0]), 'big_img': np.array(frames[n, 1])}
    start = time.monotonic()
    if (before_upload := getattr(engine.guard, 'before_upload', None)) is not None:
      before_upload()
    result = engine.run(pair, transforms, inputs)
    spent = time.monotonic() - start
    # As the model worker does: refresh the power check a frame early, between two pictures
    if engine.guard.check_at is not None and time.monotonic() + .080 >= engine.guard.check_at:
      engine.guard.check_at = None
      engine.guard.check()
    time.sleep(max(0., .05 - spent))
    return result, spent * 1000

  for n in range(3):
    step(n)
  engine.reset()
  times, sampling, results = [], [], []
  for n in range(len(frames)):
    result, spent = step(n)
    times.append(spent)
    sampling.append(getattr(engine, 'sample_ms', 0.))
    results.append({k: np.array(v) for k, v in result.items() if isinstance(v, np.ndarray)})
  engine.guard.check()
  np.savez(folder / f'{mode}.npz', times=times, sampling=sampling, loaded=loaded,
           **{f'out_{k}': np.stack([r[k] for r in results]) for k in results[0]})
  os._exit(0)  # like the model worker: the power watch stops together with the owner


def differences(first, second):
  """Largest and typical change of every output, and as a share of how much that output moves over the recording."""
  rows = {}
  for key in sorted(k for k in first if k.startswith('out_')):
    a, b = first[key].astype(np.float64), second[key].astype(np.float64)
    if a.shape != b.shape:
      raise ValueError(f'{key} has another shape')
    change, spread = np.abs(a - b), a.std(axis=0).mean()
    rows[key[4:]] = {'max': float(change.max()), 'mean': float(change.mean()), 'share': float(change.mean() / spread) if spread > 0 else 0.}
  return rows


def report(folder):
  runs = {mode: dict(np.load(folder / f'{mode}.npz')) for mode in MODES}
  own, new = differences(runs['whole'], runs['again']), differences(runs['whole'], runs['shrunk'])
  timing = {mode: {'ms_p50_p95_p99_max': np.percentile(r['times'], [50, 95, 99, 100]).round(2).tolist(),
                   'over_35_ms': int((r['times'] > 35).sum()), 'shrinking_ms_p50': round(float(np.median(r['sampling'])), 2)} for mode, r in runs.items()}
  return {'pictures': len(runs['whole']['times']), 'timing': timing, 'outputs': {k: {'by_itself': own[k], 'shrunk': new[k]} for k in own}}


def main():
  cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  cli.add_argument('segment', type=Path)
  cli.add_argument('--frames', type=int, default=100)
  cli.add_argument('--out', type=Path)
  cli.add_argument('--child', choices=MODES, help=argparse.SUPPRESS)
  args = cli.parse_args()
  if args.child:
    return child(args.child, args.segment)
  if not 20 <= args.frames <= 120:
    cli.error('20 to 120 pictures')
  if not parked(wait=True):
    raise SystemExit('Park first. With the ignition on, turn on Force offroad and stay in P.')
  with tempfile.TemporaryDirectory(dir='/dev/shm', prefix='compare-upload-') as name:
    folder = Path(name)
    prepare(args.segment, args.frames, folder)
    for mode in MODES:
      print('running', mode, flush=True)
      code = subprocess.run([sys.executable, __file__, str(folder), '--child', mode], timeout=240, check=False).returncode
      if code:
        raise SystemExit(f'{mode} stopped with {code}')
    result = report(folder)
  if args.out:
    args.out.write_text(json.dumps(result, indent=1))
  print(json.dumps(result, indent=1))


if __name__ == '__main__':
  main()
