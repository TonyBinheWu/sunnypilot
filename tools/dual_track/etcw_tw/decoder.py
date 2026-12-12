"""Bounded CPU decoder for the verified ETCW 56320 supercombo output, offline only."""
import hashlib
from pathlib import Path
from time import perf_counter_ns
import tracemalloc

import numpy as np

from . import SHA256

BYTES = 798_295_893
SHAPE = (1, 18452)

# Fixed offsets independently read from this exact artifact's output_slices. No code from a pickle is executed.
SLICES = {name: slice(start, end) for name, start, end in (
  ('lane_lines', 0, 528), ('lane_lines_prob', 528, 536), ('road_edges', 536, 800), ('meta', 800, 855),
  ('desire_pred', 855, 887), ('pose', 887, 899), ('wide_from_device_euler', 899, 905),
  ('road_transform', 905, 917), ('plan', 917, 1907), ('lead', 1907, 2051), ('lead_prob', 2051, 2054),
  ('desire_state', 2054, 2062), ('action', 2062, 2066), ('hidden_state', 2066, 18450), ('pad', 18450, 18452))}
SHAPES = {'lane_lines': (1, 4, 33, 2), 'road_edges': (1, 2, 33, 2), 'pose': (1, 6),
          'wide_from_device_euler': (1, 3), 'road_transform': (1, 6), 'plan': (1, 33, 15),
          'lead': (1, 3, 6, 4), 'action': (1, 2)}
FIELDS = tuple((name, SLICES[name], shape, shape[:2]+(2, 24) if name == 'lead' else (1, 2, -1))
               for name, shape in SHAPES.items())


def verify_base(path):
  path = Path(path)
  with path.open('rb') as file:
    if path.stat().st_size != BYTES or hashlib.file_digest(file, 'sha256').hexdigest() != SHA256:
      raise ValueError('wrong ETCW base artifact')
  return SHA256


def _check(packet):
  if not isinstance(packet, np.ndarray) or packet.shape != SHAPE or packet.dtype != np.float32:
    raise ValueError('wrong ETCW output layout')
  if not np.isfinite(packet).all():
    raise ValueError('non-finite ETCW output')


def decode(packet):
  """Consume one complete output. Retain no device buffer and never overwrite the recurrent state."""
  _check(packet)
  # All public heads are packed before the 16,384-value hidden state. Own just the prefix.
  data = packet[:, :2066].copy()
  out = {}
  for name, field, shape, group in FIELDS:
    block = data[:, field].reshape(group)
    mean, std = block[..., 0, :].reshape(shape), block[..., 1, :].reshape(shape)
    np.minimum(std, 11., out=std)
    np.exp(std, out=std)
    out[name], out[name+'_stds'] = mean, std
  for name in ('lane_lines_prob', 'meta', 'lead_prob'):
    field = data[:, SLICES[name]]
    np.negative(field, out=field)
    np.minimum(field, 11., out=field)
    np.exp(field, out=field)
    field += 1.
    np.reciprocal(field, out=field)
    out[name] = field
  for name, shape in (('desire_state', (1, 8)), ('desire_pred', (1, 4, 8))):
    field = data[:, SLICES[name]].reshape(shape)
    with np.errstate(over='ignore'):
      field -= field.max(axis=-1, keepdims=True)
    np.exp(field, out=field)
    field /= field.sum(axis=-1, keepdims=True)
    out[name] = field
  return out


def reference(packet):
  """Use the shipped generic parser and the public head selection of Inference.run."""
  from openpilot.sunnypilot.modeld_v2.parse_model_outputs import Parser
  _check(packet)
  full = packet.copy()
  parsed = Parser().parse_outputs({k: full[:, s] for k, s in SLICES.items()})
  return {key: value for key, value in parsed.items() if key not in ('hidden_state', 'pad') and not key.endswith('_hypotheses')}


def benchmark(iterations=1000):
  if not 20 <= iterations <= 20000:
    raise ValueError('20 to 20000 iterations required')
  rng = np.random.default_rng(20261213)
  packets = [rng.normal(0., scale, size=SHAPE).astype(np.float32) for scale in (0., .1, 1., 3., 10., 24.)]
  for packet in packets:
    a, b = reference(packet), decode(packet)
    if a.keys() != b.keys():
      raise ValueError('output contract mismatch')
    for k in a:
      np.testing.assert_array_equal(a[k], b[k], strict=True)
  functions = {'stock': reference, 'preview': decode}
  times = {name: [] for name in functions}
  for i in range(iterations):
    packet = packets[i % len(packets)]
    for name in (('stock', 'preview') if i % 2 else ('preview', 'stock')):
      start = perf_counter_ns()
      functions[name](packet)
      times[name].append((perf_counter_ns()-start)/1000.)
  result = {'iterations': iterations, 'heads': len(a), 'synthetic_input': True}
  for name, fn in functions.items():
    tracemalloc.start()
    try:
      output = fn(packets[2])
      retained, peak = tracemalloc.get_traced_memory()
      del output
    finally:
      tracemalloc.stop()
    result[name] = {'p50_us': round(float(np.percentile(times[name], 50)), 3),
                    'p95_us': round(float(np.percentile(times[name], 95)), 3),
                    'traced_bytes': retained, 'peak_traced_bytes': peak}
  return result
