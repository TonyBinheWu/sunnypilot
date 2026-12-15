"""Offroad, read-only comparison of the Dual 256 action head. No publishers or parameter writes."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path
import time

import numpy as np

from openpilot.common import device_inference, sunny_models
from openpilot.sunnypilot.modeld_v2.foveation import _offroad
from . import MODEL, SHA256
from .decoder import verify_base
from .paired import PairedETCW

ROW_HASH = '53991112e9410ac312635f9bd90b430848ffc306befb50be9ec54ca1c5a85b69'
WEIGHTS = '5f4f31b3ef7ce3afbb82f3f75d8d2e191068447357197c0c34ba894d82bd24a5'
BIAS = 'bb909f19b50333a72a2c3cea65e207cd2f00c8f5625220aa0a2a7df70c6ac11e'
SHAPE = (2, 6, 128, 256)
WARMUP = 132
COUNT = 100


def read_row(path):
  with path.open('rb') as f:
    data = f.read(1153)
  if sha256(data).hexdigest() != ROW_HASH:
    raise ValueError('wrong research row')
  row = np.load(io.BytesIO(data), allow_pickle=False)
  if row.dtype != np.float16 or row.shape != (512,) or not np.isfinite(row).all():
    raise ValueError('invalid row')
  return row


def projection(weights, bias, row, features, base, original):
  # Check both baseline actions before estimating the independent longitudinal readout.
  if (features.shape != (512,) or base.shape != (2,) or original.shape != (2,) or
      features.dtype != np.float16 or base.dtype != np.float16):
    raise ValueError('invalid action tap')
  x = features.astype(np.float32)
  y = ((weights @ x + bias).astype(np.float16) + base).astype(np.float32)
  if not np.isfinite(y).all() or not np.allclose(y, original, atol=.002, rtol=.002):
    raise ValueError('baseline reconstruction mismatch')
  estimated = float(np.float16(row @ x + bias[1]) + base[1])
  if not np.isfinite(estimated):
    raise ValueError('invalid projection')
  return estimated, float(np.max(np.abs(y-original)))


def layout(header, blob):
  # Offsets apply exclusively to the SHA-pinned plain ETCW 56320 artifact.
  calls = header['calls']
  def slot(call, i):
    a = calls[call]['args'][i]
    return a['buffer'], a['offset'], a['nbytes']
  if (len(calls) != 474 or slot(463, 0) != (0, 0, 8) or slot(470, 0) != (0, 4096, 1024)
      or slot(471, 34) != (0, 0, 8) or slot(471, 35) != (0, 4096, 1024)
      or slot(471, 36) != (591, 0, 2048) or slot(471, 37) != (592, 0, 4)):
    raise ValueError('unexpected compiled action buffers')

  def load(index, digest):
    data = blob[slice(*header['buffers'][index]['init'])]
    if sha256(data).hexdigest() != digest:
      raise ValueError('action weights mismatch')
    return np.frombuffer(data, dtype='<f2').astype(np.float32)
  return load(591, WEIGHTS).reshape(2, 512), load(592, BIAS)


def audit(model_path, row_path, fixture_path):
  # No GPU access. This fixture only contains the two desktop ONNX runs on
  # the catalog's built-in check frame, not the AMD-specific expected packet.
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts
  verify_base(model_path)
  parts, _ = read_parts(str(model_path))
  weights, bias = layout(*parts['run'])
  row = read_row(row_path).astype(np.float32)
  with fixture_path.open('rb') as f:
    data = f.read(2035)
  if sha256(data).hexdigest() != 'd5c4abb4160fa8336854a937f6cc1b437664351266da0fdaf8b41431fe42beaf':
    raise ValueError('unrecognized reference')
  with np.load(io.BytesIO(data), allow_pickle=False) as sample:
    student, original = sample['student'], sample['original']
    score, error = projection(weights, bias, row, sample['x'], sample['base'], original)
    if student[0] != original[0] or score != student[1] or error != 0:
      raise ValueError('desktop reference mismatch')
  return {'base_sha256': SHA256, 'row_sha256': ROW_HASH, 'fixture': 'desktop_onnx', 'baseline': float(original[1]),
          'candidate': score, 'hardware_inference': False, 'driving_validated': False}


def synthetic():
  # Deterministic, non-personal inputs for repeatable cold and warm passes.
  rng = np.random.Generator(np.random.PCG64(56320))
  bank = rng.integers(16, 236, (8, *SHAPE), dtype=np.uint8)
  for i in range(WARMUP+COUNT):
    yield bank[i % len(bank)]


def summarize(times):
  values = np.asarray(times, dtype=float)
  if values.shape != (COUNT,) or not np.isfinite(values).all() or np.any(values <= 0):
    raise ValueError('incomplete timings')
  return {'median_ms': float(np.median(values)), 'p95_ms': float(np.percentile(values, 95)),
          'max_ms': float(values.max()), 'over_50ms': int(np.count_nonzero(values > 50.))}


def measure(engine, tap=None):
  engine.reset(1)
  elapsed, scores, errors = [], [], []
  for i, image in enumerate(synthetic()):
    engine.check()
    started = time.monotonic_ns()
    original = engine.step(0, image)['action'][0]
    if tap is not None:
      score, error = tap(original)
      errors.append(error)
    else:
      score = original[1]
    duration = (time.monotonic_ns()-started)*1e-6
    engine.check()
    if i >= WARMUP:
      elapsed.append(duration)
      scores.append([*original, score])
    # Do not drive the replay faster than 20 Hz. Exclude idle time from the report.
    if duration < 50.:
      time.sleep((50.-duration)*.001)
  values = np.array(scores, dtype=float)
  if values.shape != (COUNT, 3) or not np.isfinite(values).all():
    raise ValueError('invalid action outputs')
  return summarize(elapsed), values, max(errors, default=0.)


class ParkedEngine(PairedETCW):
  def __init__(self, path):
    from openpilot.common.params import Params
    from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked
    self.params = Params()
    self.mode = parking_mode(self.params)
    self.parked = strictly_parked
    self.check_parking(wait=True)
    super().__init__(path)

  def check_parking(self, *, wait=False):
    if (not self.mode or not self.parked(self.params, self.mode, wait=wait) or
        any(self.params.get_bool(k) for k in ('UsbGpuActive', 'UsbGpuLoading'))):
      raise RuntimeError('parked session unavailable or GPU busy')

  def check(self):
    self.check_parking()
    super().check()


def run(row_path):
  if not device_inference.PHYSICAL or not device_inference.C4:
    raise RuntimeError('requires a parked C4 with Chestnut')
  _offroad()
  if sunny_models.RUNTIME_REF != '92b742f711c7d216fd3ed7a46a30a959e3c43bd4':
    raise RuntimeError('unexpected catalog runtime')
  row = read_row(row_path).astype(np.float32)
  path = sunny_models.model_file(MODEL)
  # PairedETCW verifies the entire artifact, the runtime and the built-in test
  # frame first. No modification to the checkpoint, test frame or GPU weights.
  engine = ParkedEngine(path)
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts
  parts, _ = read_parts(str(path))
  weights, bias = layout(*parts['run'])
  del parts
  engine.set_long_time(.875)
  scratch = engine.run.buffers[0].view(5120, 0).ensure_allocated()

  def tap(original):
    # The stock step has already synchronized the output before this independent read.
    data = np.frombuffer(scratch.as_memoryview(), dtype='<f2')
    return projection(weights, bias, row, data[2048:2560], data[:2], original)

  baseline, ref, _ = measure(engine)
  shadow, candidate, error = measure(engine, tap)
  engine.check()
  if not np.allclose(ref[:, :2], candidate[:, :2], atol=.002, rtol=.002):
    raise ValueError('baseline changed between passes')
  return {'base_sha256': SHA256, 'row_sha256': ROW_HASH, 'input': 'synthetic', 'hardware': 'C4/USB-gfx1200',
          'head': 'CPU offline reconstruction', 'baseline': baseline, 'with_readback': shadow,
          'warmup': WARMUP, 'measured': COUNT, 'baseline_max_abs_error': error,
          'mean_abs_change': float(np.abs(candidate[:, 2]-candidate[:, 1]).mean()), 'driving_validated': False}


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--row', required=True, type=Path)
  mode = parser.add_mutually_exclusive_group(required=True)
  mode.add_argument('--audit-fixture', type=Path, help='CPU only, no live input')
  mode.add_argument('--parked-replay', action='store_true', help='requires a separate idle RX 9060 session')
  args = parser.parse_args()
  result = run(args.row) if args.parked_replay else audit(sunny_models.model_file(MODEL), args.row, args.audit_fixture)
  print(json.dumps(result, allow_nan=False, indent=2))
