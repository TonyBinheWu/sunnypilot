"""Fit a local replay-only assistant to the actions of one driver. No messaging publishers."""

from collections import defaultdict
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
from statistics import mean, median
import sys

import numpy as np

from .samples import brake_onset, manual_runs, steady_gaps, stops, vehicle_key


FIRMWARE = Path(__file__).resolve().parents[3] / 'system/hardware/chestnut/gfx1200'
FW_BASE = 'https://gitlab.com/kernel-firmware/linux-firmware/-/raw/1e2c15348485939baf1b6d1f5a7a3b799d80703d/amdgpu/'


def fit(x, y, device, *, weights=None, steps=128):
  x = np.asarray(x, dtype=np.float32)
  y = np.asarray(y, dtype=np.float32)
  initial = np.asarray(weights, dtype=np.float32) if weights is not None else np.zeros(x.shape[1], dtype=np.float32)
  if device == 'CPU':
    w = initial.copy()
  else:
    from tinygrad import Device, Tensor
    guard = Device[device].carrot_power_guard
    w = Tensor(initial, device=device).contiguous().realize()
  rng = np.random.default_rng(814)
  for _ in range(steps):
    ix = rng.integers(len(y), size=64) if steps > 1 else slice(None)
    if device == 'CPU':
      # Exact gradient of the same robust loss. The small onroad update never starts a compiler.
      inputs = x[ix]
      err = inputs @ w - y[ix]
      grad = inputs.T @ (err / np.sqrt(1 + err * err)) / len(inputs) + 0.004 * w
      w -= 0.08 * grad
      continue
    guard.check()
    inputs = Tensor(x[ix], device=device)
    target = Tensor(y[ix], device=device)
    err = (inputs * w).sum(axis=1) - target
    loss = ((1 + err.square()).sqrt() - 1).mean() + 0.002 * w.square().sum()
    (grad,) = loss.gradient(w)
    w = (w - 0.08 * grad).detach().realize()
  values = w.tolist()
  if not all(map(math.isfinite, values)):
    raise ValueError('nonfinite_fit')
  return values


def gap_features(v):
  return [1.0, min(v, 45.0) / 30.0]


def estimate(weights, features):
  return sum(w * f for w, f in zip(weights, features, strict=True))


def timed_events(path, clock, car_ids):
  from openpilot.tools.lib.logreader import LogReader

  for event in LogReader(str(path), sort_by_time=True, only_union_types=True):
    key = event.which()
    if key == 'carParams' and event.valid and not event.carParams.notCar and event.carParams.carFingerprint:
      car_ids.add(vehicle_key(event.carParams))
    if key == 'qRoadEncodeIdx' and event.valid and event.qRoadEncodeIdx.timestampSof:
      clock.setdefault('video', event.qRoadEncodeIdx.timestampSof * 1e-9)
    if key == 'carState':
      clock.setdefault('log', event.logMonoTime * 1e-9)
    yield event


def collect(paths):
  by_model = defaultdict(lambda: {'gaps': [], 'stops': []})
  for segment, path in paths:
    clock = {}
    car_ids = set()
    segment_samples = defaultdict(lambda: {'gaps': [], 'stops': []})
    for run in manual_runs(timed_events(path, clock, car_ids)):
      bucket = segment_samples[run[0].model_id]
      bucket['gaps'].extend(steady_gaps(run))
      start = clock.get('video', clock['log'])
      bucket['stops'].extend((segment, start, seq, onset) for seq, onset in stops(run))
    if len(car_ids) == 1:
      for model_id, samples in segment_samples.items():
        bucket = by_model[(next(iter(car_ids)), model_id)]
        for key in ('gaps', 'stops'):
          bucket[key].extend(samples[key])
  return by_model


def before_stop(seq, index):
  return None if index is None else round(seq[-3].t - seq[index].t, 2)


def compare(training, heldout, device):
  reports = []
  for model_id, samples in heldout.items():
    raw = training.get(model_id, {})
    gaps = raw.get('gaps', [])
    stops_train = raw.get('stops', [])
    car, model = model_id
    result = {
      'car': car.partition('@')[0],
      'model': model,
      'trainGaps': len(gaps),
      'trainStops': len(stops_train),
      'testGaps': len(samples['gaps']),
      'testStops': len(samples['stops']),
      'stopEvents': [],
      'weights': {},
    }
    if len(gaps) >= 30 and samples['gaps']:
      w = fit([gap_features(v) for v, _ in gaps], [h for _, h in gaps], device)
      # Compare the learned gap only against actual held-out manual driving.
      # modelV2.action does not publish a target time headway.
      speeds = [v for v, _ in gaps]
      low, high = min(speeds), max(speeds)
      supported = [(v, h) for v, h in samples['gaps'] if low <= v <= high]
      if supported:
        predicted = [estimate(w, gap_features(v)) for v, _ in supported]
        actual = [h for _, h in supported]
        result.update(
          gapPredicted=median(predicted),
          gapActual=median(actual),
          gapCount=len(actual),
          gapMAE=mean(abs(p - a) for p, a in zip(predicted, actual, strict=True)),
        )
        result['weights']['gap'] = w
    if len(stops_train) >= 3 and samples['stops']:
      rows = [r for _, _, approach, _ in stops_train for r in approach]
      # Learn the discrepancy from the large model; each prediction still uses its recorded action.
      w = fit([r.motion_features() for r in rows], [r.a - r.model_a for r in rows], device)
      result['weights']['accelerationResidual'] = w
      for segment, start, seq, actual in samples['stops']:
        base = brake_onset([r.model_a for r in seq])
        assistant = brake_onset([r.model_a + estimate(w, r.motion_features()) for r in seq])
        result['stopEvents'].append(
          {
            'segment': segment,
            'stopTime': round(seq[-3].t - start, 2),
            'actual': before_stop(seq, actual),
            'large': before_stop(seq, base),
            'assisted': before_stop(seq, assistant),
          }
        )
      pairs = [e for e in result['stopEvents'] if e['large'] is not None and e['assisted'] is not None]
      if pairs:
        result['pairedStops'] = len(pairs)
        result['largeMAE'] = mean(abs(e['large'] - e['actual']) for e in pairs)
        result['assistedMAE'] = mean(abs(e['assisted'] - e['actual']) for e in pairs)
    reports.append(result)
  return reports


def training_device():
  from openpilot.common.big_model_catalog import storage
  from openpilot.selfdrive.modeld.egpu_power import configure_chestnut_power
  from openpilot.selfdrive.alpamayo.install import LLVM_FILE

  from openpilot.selfdrive.modeld.egpu_power_guard import attach
  cap = configure_chestnut_power()
  root = storage()
  cache = root / 'driver-preference-runtime'
  if 'tinygrad' in sys.modules:
    raise RuntimeError('Driver preference GPU setup requires a fresh process')
  os.environ.update(DEV='USB+AMD:LLVM', GMMU="0", JIT_BATCH_SIZE="0", PARALLEL="0",
                    ALLOW_DEVICE_USAGE="1", XDG_CACHE_HOME=str(cache), CACHEDB=str(cache / "compiler.db"))
  # AGNOS provides LLVM; when present prefer the newer, verified gfx1200
  # toolchain installed alongside lat2v. Its z3 dependency lives in the same directory.
  compiler_dir = root / 'lat2v/runtime'
  if (compiler_dir / LLVM_FILE).is_file():
    if (compiler_dir / 'libz3.so.4').is_file():
      ctypes.CDLL(str(compiler_dir / 'libz3.so.4'), mode=ctypes.RTLD_GLOBAL)
    os.environ["LLVM_PATH"] = str(compiler_dir / LLVM_FILE)
  sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "tinygrad_repo"))
  from tinygrad.runtime.autogen.am.fw import hashes
  # Populate only the checkout's matching tinygrad cache; its stock loader
  # independently checks every digest again before handing it to the card.
  directory = cache / 'tinygrad/downloads/fw'
  directory.mkdir(parents=True, exist_ok=True)
  firmware = sorted(FIRMWARE.glob('*.bin'))
  if len(firmware) != 8:
    raise RuntimeError('incomplete gfx1200 firmware bundle')
  for file in firmware:
    target = directory / hashlib.md5((FW_BASE + file.name).encode()).hexdigest()
    expected = hashes[file.name]
    if target.is_file() and hashlib.sha256(target.read_bytes()).hexdigest() == expected:
      continue
    data = file.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
      raise ValueError(f'wrong gfx1200 firmware: {file.name}')
    temp = target.with_name(target.name + f'.{os.getpid()}.tmp')
    temp.write_bytes(data)
    temp.replace(target)
  from tinygrad import Device

  gpu = Device['AMD']
  if not gpu.is_usb() or gpu.arch != 'gfx1200':
    raise RuntimeError('usb_gfx1200_required')
  gpu.carrot_power_guard = attach(gpu, cap)
  return 'AMD'


def main():
  # Only the supervisor supplies the input list. Stop even if it dies while a kernel is blocked.
  import signal

  parent_pid = int(sys.argv[1])
  if ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) or os.getppid() != parent_pid:
    raise RuntimeError('supervisor_unavailable')
  os.nice(10)
  job = json.load(sys.stdin)

  def routes(names):
    return {segment.rsplit('--', 1)[0] for segment, _ in names}

  if routes(job['training']) & routes(job['test']):
    raise ValueError('overlapping_routes')
  use_gpu = job.get('backend', 'AMD') == 'AMD'
  if use_gpu:
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    try:
      claim_gpu_owner()
    except RuntimeError as exc:
      if isinstance(exc.__cause__, BlockingIOError):
        raise ValueError('gpu_in_use') from exc
      raise
  training = collect(job['training'])
  heldout = collect(job['test'])
  if not (training.keys() & heldout.keys()):
    raise ValueError('no_matching_manual_data')
  device = training_device() if use_gpu else 'CPU'
  reports = compare(training, heldout, device)
  if not any(r['weights'] for r in reports):
    raise ValueError('insufficient_manual_examples')
  # stdout is a private response channel, not a device parameter or a driving-model path.
  print(json.dumps({'backend': 'USB AMD gfx1200' if use_gpu else 'CPU', 'reports': reports}, allow_nan=False), file=sys.__stdout__)


if __name__ == '__main__':
  sys.stdout = sys.stderr
  try:
    main()
  except Exception as exc:
    print(json.dumps({'error': str(exc)[:200] or type(exc).__name__}), file=sys.__stdout__)
    raise
