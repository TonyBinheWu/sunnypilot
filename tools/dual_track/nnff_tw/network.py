"""Frozen KIA_EV6 Flux inference and a single-input sensitivity experiment."""
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from ..etcw_tw.recording import LOOKAHEAD

WEIGHTS = Path(__file__).resolve().parents[3] / 'opendbc_repo/opendbc/car/torque_data/lat_models/KIA_EV6.json'
DIGEST = '1b16d459559ae7a82097847c9f18a236a20d8a19f6e43c94809443f227dcc2e9'


@lru_cache(maxsize=1)
def weights():
  raw = WEIGHTS.read_bytes().replace(b'\r\n', b'\n')
  if sha256(raw).hexdigest() != DIGEST:
    raise ValueError('unverified KIA_EV6 network')
  model = json.loads(raw)
  layers = []
  for layer in model['layers']:
    w, b = (np.asarray(next(v for k, v in layer.items() if k.endswith(key)), np.float32).T for key in ('_W', '_b'))
    layers.append((w, b, layer['activation']))
  return np.array(model['input_mean'], np.float32).T, np.array(model['input_std'], np.float32).T, layers


def forward(batch):
  x = np.asarray(batch, np.float32)
  if x.ndim != 2 or x.shape[1] != 18 or not np.isfinite(x).all():
    raise ValueError('expected a finite batch of 18 inputs')
  mean, scale, layers = weights()
  x = (x-mean)/scale
  for w, b, activation in layers:
    x = x @ w + b
    if activation == 'σ':
      x = 1 / (1 + np.exp(-x))
    elif activation != 'identity':
      raise ValueError('unsupported layer')
  if not np.isfinite(x).all():
    raise ValueError('invalid network output')
  return x[:, 0]


def sensitivity(batch, original, preview, offsets):
  """A 16 m estimate is NOT a planner. Vary just the nearest future input, freeze all other 17."""
  def curvature(y):
    return 2*y/(LOOKAHEAD**2+y*y)

  speed = batch[:, 0]
  if np.any(speed <= 0) or offsets.shape != (len(batch), 4):
    raise ValueError('invalid speed or time offsets')
  delta_t = np.abs(offsets - (LOOKAHEAD/speed)[:, None])
  slot = delta_t.argmin(axis=1)
  paired = (delta_t.min(axis=1) <= .25) & np.isfinite(original) & np.isfinite(preview)
  variant = batch[paired].copy()
  delta = speed[paired]**2 * (curvature(preview[paired])-curvature(original[paired]))
  variant[np.arange(len(variant)), 7+slot[paired]] += delta
  base = forward(batch[paired])
  return paired, base, forward(variant)
