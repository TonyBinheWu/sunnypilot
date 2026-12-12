"""Private offline EV6 residual network. No parameter writes, runtime loader or CAN interface."""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

import numpy as np

from .network import DIGEST, forward
from .learning_data import COMMAND, MOTION, FRAME, RUN, WIDTH

FORMAT = 'ev6-nnff-shadow-1'
HIDDEN = 24
LIMITS = np.array([.01, .40])
LOSS_SCALE = np.array([.004, .05])
# Normalizers are fixed before seeing data. Includes acceleration/roll increments.
SCALE = np.array([.6, .12, .04, .25, .20, .12, .5, .6, .8, 1., .01, .01, .01, .02, .03, .04, .05])


def features(x):
  if x.ndim != 2 or x.shape[1] != 18 or not np.isfinite(x).all() or not np.all((x[:, 0] >= 5) & (x[:, 0] < 45)):
    raise ValueError('expected 18 finite EV6 inputs in the research speed range')
  z = x[:, 1:].astype(float, copy=True)
  z[:, 3:10] -= z[:, :1]
  z[:, 10:17] -= z[:, 2:3]
  z = np.clip(z/SCALE, -4., 4.)
  # Speed is even under reflection. All other inputs change sign. No bias terms.
  return np.column_stack((z, z * ((x[:, :1]-20)/15)))


def baseline(x):
  # Column 2 is the current desired acceleration used as a naive 300 ms prediction.
  return np.column_stack((forward(x), x[:, 1]))


@dataclass(frozen=True)
class Residual:
  hidden: np.ndarray
  head: np.ndarray

  def __post_init__(self):
    for w, shape in ((self.hidden, (34, HIDDEN)), (self.head, (HIDDEN, 2))):
      if w.shape != shape or not np.isfinite(w).all() or np.max(abs(w)) > 8:
        raise ValueError('invalid weights')
      w.setflags(write=False)

  def delta(self, x):
    return LIMITS*np.tanh(np.tanh(features(x) @ self.hidden) @ self.head)

  def predict(self, x, frame, run):
    return baseline(x)+remove_offset(self.delta(x), frame, run)

  def export(self, path):
    # Deliberately different from both Flux and OTA formats. Include no sample data.
    data = {'format': FORMAT, 'base': DIGEST, 'hidden': self.hidden.tolist(), 'head': self.head.tolist()}
    payload = json.dumps(data, separators=(',', ':'), allow_nan=False).encode('ascii')
    with Path(path).open('xb') as f:
      f.write(payload)
    return sha256(payload).hexdigest()

  @classmethod
  def load(cls, path, expected_digest):
    with Path(path).open('rb') as f:
      raw = f.read(65537)
    if len(raw) > 65536 or sha256(raw).hexdigest() != expected_digest:
      raise ValueError('invalid candidate digest or size')
    obj = json.loads(raw)
    if not isinstance(obj, dict) or set(obj) != {'format', 'base', 'hidden', 'head'} or obj['format'] != FORMAT or obj['base'] != DIGEST:
      raise ValueError('incompatible candidate')
    return cls(np.array(obj['hidden'], dtype=float), np.array(obj['head'], dtype=float))


def remove_offset(delta, frame, run):
  """Causal 20-frame EMA. Reset on a missing input, never on a missing future label."""
  out = delta.copy()
  if delta.shape != (len(frame), 2) or len(frame) != len(run) or not np.isfinite(delta).all():
    raise ValueError('invalid residual sequence')
  for i, value in enumerate(delta[:, 0]):
    if i == 0 or run[i] != run[i-1] or frame[i] != frame[i-1]+1:
      average = value
    else:
      average += .05*(value-average)
    out[i, 0] = value-average
  return np.clip(out, -LIMITS, LIMITS)


def differences(rows, gap=6):
  """Index pairs at fixed frame distance within one uninterrupted segment."""
  if gap < 1:
    raise ValueError('positive frame interval required')
  valid = (rows[gap:, RUN] == rows[:-gap, RUN]) & (rows[gap:, FRAME]-rows[:-gap, FRAME] == gap)
  labeled = np.isfinite(rows[:, COMMAND:MOTION+1]).all(axis=1)
  index = np.flatnonzero(valid & labeled[gap:] & labeled[:-gap])
  return index, index+gap


def examples(rows):
  if rows.ndim != 2 or rows.shape[1] != WIDTH or not np.isfinite(rows[:, FRAME:]).all():
    raise ValueError('invalid training data')
  a, b = differences(rows)
  if not len(a):
    raise ValueError('no continuous pairs')
  x = rows[:, :18]
  z = features(x)
  error = rows[:, COMMAND:MOTION+1]-baseline(x)
  target = np.column_stack((error[b, 0]-error[a, 0], error[a, 1]))
  return z[a], z[b], target


def gradient(za, zb, target, weights, hidden, head):
  """Huber losses for change in command and future lateral motion. DC offsets cancel."""
  a, b = np.tanh(za @ hidden), np.tanh(zb @ hidden)
  pa, pb = np.tanh(a @ head), np.tanh(b @ head)
  prediction = np.column_stack((pb[:, 0]-pa[:, 0], pa[:, 1]))*LIMITS
  diff = (prediction-target)/LOSS_SCALE
  clipped = np.clip(diff, -1., 1.)
  loss = np.mean(weights*(diff*clipped - .5*clipped**2))
  g = weights*clipped*(LIMITS/LOSS_SCALE)/diff.size
  ga = g*[-1., 1.]*(1.-pa**2)
  gb = g*[1., 0.]*(1.-pb**2)
  dh = za.T @ ((ga @ head.T)*(1.-a**2)) + zb.T @ ((gb @ head.T)*(1.-b**2))
  return loss, dh, a.T @ ga+b.T @ gb


def fit(training, validation, *, epochs=24, seed=461):
  """Fit only on training trips. Select the epoch by validation MAE, never by test scores."""
  if not training or not 1 <= epochs <= 200:
    raise ValueError('missing training trips or invalid epochs')
  trips = [examples(rows) for rows in training]
  za, zb, y = [np.concatenate(xs) for xs in zip(*trips, strict=True)]
  _, _, vy = examples(validation)
  va, vb = differences(validation)
  vz = features(validation[:, :18])
  # Downweight dominant trips without making tiny trips dominant.
  weight = np.concatenate([np.full(len(a), 1/np.sqrt(len(a))) for a, _, _ in trips])[:, None]
  weight /= weight.mean()
  rng = np.random.default_rng(seed)
  params = [rng.normal(0., .09, (34, HIDDEN)), np.zeros((HIDDEN, 2))]
  m = [np.zeros_like(p) for p in params]
  v = [np.zeros_like(p) for p in params]
  history = []
  best = None
  step = 0
  for epoch in range(1, epochs+1):
    order = rng.permutation(len(y))
    for i in range(0, len(order), 512):
      idx = order[i:i+512]
      _, dh, do = gradient(za[idx], zb[idx], y[idx], weight[idx], *params)
      step += 1
      for j, grad in enumerate((dh, do)):
        m[j] = .9*m[j]+.1*grad
        v[j] = .999*v[j]+.001*grad**2
        params[j] -= .003*(m[j]/(1-.9**step))/(np.sqrt(v[j]/(1-.999**step))+1e-8)
    raw = np.tanh(np.tanh(vz @ params[0]) @ params[1])*LIMITS
    update = remove_offset(raw, validation[:, FRAME], validation[:, RUN])
    val = np.mean(abs(np.column_stack((update[vb, 0]-update[va, 0], update[va, 1]))-vy), axis=0)
    score = float(np.mean(val/LOSS_SCALE))
    history.append({'epoch': epoch, 'score': score, 'mae': val.tolist()})
    if best is None or score < best[0]:
      best = score, epoch, Residual(*(w.copy() for w in params))
  return best[2], best[1], history
