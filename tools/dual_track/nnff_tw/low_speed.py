"""Causal low-speed motion forecast for offline NNFF research. No actuator output."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from .learning_data import CURRENT, FRAME, MOTION, RUN
from .residual import LIMITS, differences

FORMAT = 'ev6-motion-shadow-1'
SLOW, END = 30/3.6, 40/3.6
SEEDS = (127, 461, 816)
FEATURES, HIDDEN = 13, 12
BOUND = .10


def blend(v):
  # Unit weight below 30 km/h; zero and zero slope at 40 km/h.
  t = np.clip((END-v)/(END-SLOW), 0., 1.)
  return t*t*(3.-2.*t)


def geometry(x, current, frame, run):
  """Only current and earlier observations. No command, future label or phase input."""
  if (x.shape != (len(current), 18) or any(a.shape != (len(x),) for a in (current, frame, run))
      or not all(np.isfinite(a).all() for a in (x, current, frame, run))
      or not np.all((x[:, 0] >= 5) & (x[:, 0] < 45))):
    raise ValueError('invalid EV6 motion inputs')
  v, demand, friction, roll = x[:, :4].T
  # Invert the exact EV6 steering-angle-feedback reconstruction in replay.py.
  scale = np.interp(v, [0, 10, 20, 30], [15, 13, 10, 5])
  actual = demand-friction/(1+(scale/v)**2)
  # A discontinuity anywhere in the lookback invalidates that history.
  block = np.cumsum(np.r_[True, (np.diff(frame) != 1) | (np.diff(run) != 0)])[:len(v)]
  index = np.arange(len(v))

  def previous(lag):
    j = np.maximum(0, index-lag)
    return np.where((index >= lag) & (block == block[j]), j, index)

  trend = []
  for lag in (2, 5):
    j = previous(lag)
    ratio = (v/v[j])**2
    trend.extend(((actual-actual[j]*ratio)/.05, (current-current[j]*ratio)/.05))
  # Six nominal frame intervals ahead at fixed curvature. Bound the speed extrapolation.
  dv = np.clip(1.2*(v-v[previous(5)])/v, -.15, .15)
  anchor = actual*(1+dv)**2
  z = np.column_stack(((demand-actual)/.05, (current-actual)/.05, (anchor-actual)/.08, *trend,
                       (demand-x[:, 4])/.12, (demand-x[:, 6])/.05, (x[:, 7]-demand)/.2,
                       (x[:, 8]-x[:, 7])/.25, demand/.4, roll/.05))
  if not np.isfinite(anchor).all() or not np.isfinite(z).all():
    raise ValueError('nonfinite motion features')
  return anchor, np.clip(z, -3., 3.)


def training_data(rows):
  indices, _ = differences(rows)
  indices = indices[rows[indices, 0] <= END]
  anchor, z = geometry(rows[:, :18], rows[:, CURRENT], rows[:, FRAME], rows[:, RUN])
  return z[indices], rows[indices, MOTION]-anchor[indices], rows[indices, 0]


def _fit_member(z, target, weight, seed):
  # Odd residual via bias-free tanh layers. Weight trips before shuffling samples.
  rng = np.random.default_rng(seed)
  params = [rng.normal(0., .12, (FEATURES, HIDDEN)), np.zeros((HIDDEN, 1))]
  m = [np.zeros_like(w) for w in params]
  v = [np.zeros_like(w) for w in params]
  step = 0
  for _ in range(30):
    for idx in np.array_split(rng.permutation(len(z)), max(1, len(z)//256)):
      x = z[idx]
      hidden = np.tanh(x @ params[0])
      y = np.tanh(hidden @ params[1])
      # Huber transition at 0.05 m/s². Do not discard the large errors.
      g = np.clip(y-target[idx, None]/BOUND, -.5, .5)*weight[idx, None]*(1.-y*y)/len(idx)
      grads = (x.T @ ((g @ params[1].T)*(1.-hidden*hidden)), hidden.T @ g)
      step += 1
      for j, grad in enumerate(grads):
        m[j] = .9*m[j]+.1*grad
        v[j] = .999*v[j]+.001*grad**2
        params[j] -= .004*(m[j]/(1-.9**step))/(np.sqrt(v[j]/(1-.999**step))+1e-8)
  return params[0], params[1][:, 0]


@dataclass(frozen=True)
class Motion:
  hidden: np.ndarray
  head: np.ndarray
  ridge: np.ndarray

  def __post_init__(self):
    for w, shape in ((self.hidden, (len(SEEDS), FEATURES, HIDDEN)), (self.head, (len(SEEDS), HIDDEN)), (self.ridge, (FEATURES,))):
      if w.shape != shape or not np.isfinite(w).all() or np.max(abs(w)) > 8:
        raise ValueError('invalid motion parameters')
      w.setflags(write=False)

  def forecasts(self, x, current, frame, run, previous):
    """Compare neural, linear and kinematic forecasts using identical speed and correction limits."""
    anchor, z = geometry(x, current, frame, run)
    demand = x[:, 1]
    if previous.shape != demand.shape or not np.isfinite(previous).all() or np.any(abs(previous-demand) > LIMITS[1]+1e-10):
      raise ValueError('invalid parent forecast')
    weight = blend(x[:, 0])

    def mix(residual):
      candidate = demand+np.clip(anchor+np.clip(residual, -BOUND, BOUND)-demand, -LIMITS[1], LIMITS[1])
      return previous+weight*(candidate-previous)

    neural = np.mean([np.tanh(np.tanh(z @ w) @ b) for w, b in zip(self.hidden, self.head, strict=True)], axis=0)
    return {'network': mix(BOUND*neural), 'linear': mix(z @ self.ridge), 'kinematic': mix(0.)}

  def export(self, path, parent_digest):
    info = {'format': FORMAT, 'parent': parent_digest, 'hidden': self.hidden.tolist(),
            'head': self.head.tolist(), 'ridge': self.ridge.tolist()}
    raw = json.dumps(info, separators=(',', ':'), allow_nan=False).encode('ascii')
    with Path(path).open('xb') as f:
      f.write(raw)
    return sha256(raw).hexdigest()

  @classmethod
  def load(cls, path, expected_digest, parent_digest):
    with Path(path).open('rb') as f:
      raw = f.read(65537)
    if len(raw) > 65536 or sha256(raw).hexdigest() != expected_digest:
      raise ValueError('invalid motion artifact digest or size')
    data = json.loads(raw)
    if (not isinstance(data, dict) or set(data) != {'format', 'parent', 'hidden', 'head', 'ridge'}
        or data['format'] != FORMAT or data['parent'] != parent_digest):
      raise ValueError('incompatible motion artifact or parent')
    return cls(*(np.asarray(data[key], dtype=float) for key in ('hidden', 'head', 'ridge')))


def fit_motion(trips):
  blocks = [block for rows in trips if len((block := training_data(rows))[0])]
  if len(blocks) < 2:
    raise ValueError('need low-speed examples from multiple trips')
  z, target, speed = [np.concatenate(col) for col in zip(*blocks, strict=True)]
  weight = np.concatenate([np.full(len(x), 1/np.sqrt(len(x))) for x, _, _ in blocks])
  weight *= np.where(speed <= SLOW, 1., .5)
  weight /= weight.mean()
  hidden, head = zip(*(_fit_member(z, target, weight, seed) for seed in SEEDS), strict=True)
  ridge = np.linalg.solve(z.T @ (z*weight[:, None]) + .3*np.eye(FEATURES), z.T @ (weight*target))
  return Motion(np.stack(hidden), np.stack(head), ridge)
