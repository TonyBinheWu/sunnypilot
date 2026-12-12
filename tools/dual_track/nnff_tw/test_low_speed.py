"""Synthetic low-speed training, artifact, causality and paired-score checks."""
from hashlib import sha256
import json

import numpy as np
import pytest

from .learning_data import CURRENT, FRAME, MOTION, RUN, pairs
from .low_speed import BOUND, END, SLOW, Motion, blend, fit_motion, geometry
from .motion_replay import CHILD, PARENT, compare, experiment, verify
from .residual import LIMITS, Residual, differences
from .test_learning import recording, trip


def slow_trip(index):
  rows = trip(index)
  t = np.linspace(0., 8., len(rows))
  rows[:, 0] = 8.+2.5*np.sin(t)
  rows[:, CURRENT] = rows[:, 1]-.02*np.cos(t)
  rows[:, MOTION] = rows[:, 1]-.03*np.cos(t)
  return rows


@pytest.fixture(scope='module')
def model():
  return fit_motion([slow_trip(i) for i in (0, 1)])


def predict(m, rows):
  return m.forecasts(rows[:, :18], rows[:, CURRENT], rows[:, FRAME], rows[:, RUN], rows[:, 1])['network']


def test_motion_response_is_odd_bounded_and_causal(model):
  rows = slow_trip(1)
  original = rows.copy()
  y = predict(model, rows)
  np.testing.assert_array_equal(rows, original)
  np.testing.assert_allclose(y[:80], predict(model, rows[:80]), atol=1e-12)
  rows[80:, 1:18] *= 100
  rows[80:, CURRENT] *= -2
  rows[:, MOTION] = np.nan
  np.testing.assert_allclose(y[:80], predict(model, rows)[:80], atol=1e-12)
  assert np.all(abs(predict(model, rows)-rows[:, 1]) <= LIMITS[1]+1e-12)
  original[:, 1:18] *= -1
  original[:, CURRENT] *= -1
  np.testing.assert_allclose(-y, predict(model, original), atol=1e-12)


def test_geometry_recovers_actual_and_resets_inside_lag():
  rows = slow_trip(1)
  x = rows[:, :18]
  x[:, 0] = 6.
  scale = 15.-.2*x[:, 0]
  x[:, 2] = (x[:, 1]-.12)*(1+(scale/x[:, 0])**2)
  anchor, _ = geometry(x, rows[:, CURRENT], rows[:, FRAME], rows[:, RUN])
  np.testing.assert_allclose(anchor, .12)
  x[5, 0] = 7.
  x[5, 1:3] = [.12, 0.]
  anchor, _ = geometry(x, rows[:, CURRENT], rows[:, FRAME], rows[:, RUN])
  assert anchor[5] == pytest.approx(.12*1.15**2)
  # A duplicate and a skipped frame cancel in the endpoint difference.
  rows[2, FRAME] -= 1
  anchor, z = geometry(x, rows[:, CURRENT], rows[:, FRAME], rows[:, RUN])
  assert anchor[5] == pytest.approx(.12) and np.all(z[5, 5:7] == 0)
  rows[2, FRAME] += 1
  rows[3:, RUN] += 1
  anchor, _ = geometry(x, rows[:, CURRENT], rows[:, FRAME], rows[:, RUN])
  assert anchor[5] == pytest.approx(.12)


def test_blend_is_continuous_and_exact_above_transition(model):
  weights = blend(np.linspace(5., 15., 1000))
  assert np.all(np.diff(weights) <= 0) and weights[0] == 1 and weights[-1] == 0
  for v in (SLOW, END):
    assert abs(blend(v-1e-6)-blend(v+1e-6)) < 1e-10
  rows = slow_trip(4)
  rows[:, 0] = np.linspace(5., 35., len(rows))
  old = rows[:, 1]+.1
  estimates = model.forecasts(rows[:, :18], rows[:, CURRENT], rows[:, FRAME], rows[:, RUN], old)
  high = rows[:, 0] >= END
  for y in estimates.values():
    np.testing.assert_array_equal(y[high], old[high])
  assert np.max(abs(estimates['network']-estimates['kinematic'])) <= BOUND+1e-12


@pytest.mark.parametrize('bad', [0, 1, 2, CURRENT, FRAME, RUN])
def test_invalid_motion_signals_rejected(model, bad):
  rows = slow_trip(0)
  rows[1, bad] = np.nan
  with pytest.raises(ValueError, match='invalid'):
    predict(model, rows)


def test_same_pair_membership_and_no_target_as_input(model):
  def stream(future):
    for e in recording(future):
      if e.which() == 'carState':
        e.carState.vEgo = 6.
      yield e
  original, changed = (pairs(stream(case)) for case in (None, 'future'))
  first_changed = np.flatnonzero(original[:, CURRENT] != changed[:, CURRENT])[0]
  assert np.any(original[:first_changed, MOTION] != changed[:first_changed, MOTION])
  np.testing.assert_allclose(predict(model, original)[:first_changed], predict(model, changed)[:first_changed])
  rows = slow_trip(2)
  rows[50, MOTION] = np.nan
  parent = Residual(np.zeros((34, 24)), np.zeros((24, 2)))
  scores = compare(rows, parent, model)
  a, _ = differences(rows)
  idx = a[rows[a, 0] <= SLOW]
  assert scores['slow']['pairs'] == len(idx)
  assert scores['slow']['network']['p95'] == pytest.approx(np.percentile(abs(predict(model, rows)[idx]-rows[idx, MOTION]), 95))


def test_reproducible_folds_and_pinned_parent(tmp_path):
  trips = [slow_trip(i) for i in range(5)]
  root = tmp_path/'first'
  original = experiment(trips, root, cross_validation=True)
  assert sorted(f['test'] for f in original['folds']) == list(range(5))
  assert all(f['test'] != f['validation'] for f in original['folds'])
  replay = verify(root, original['motion_sha256'], trips[-2:])
  assert replay['pooled'] == original['pooled']
  trips[-1][:, MOTION] += .4
  trips[-2][:, CURRENT] *= -1
  altered = experiment(trips, tmp_path/'second')
  assert altered['pooled'] != original['pooled']
  assert altered['parent_sha256'] == original['parent_sha256']
  assert altered['motion_sha256'] == original['motion_sha256']
  with pytest.raises(ValueError, match='overlapping'):
    verify(root, original['motion_sha256'], [trips[0], trips[0]])
  with pytest.raises(ValueError, match='digest'):
    verify(root, '0'*64, trips)
  with pytest.raises(FileExistsError):
    experiment(trips, root)
  (root/PARENT).write_bytes((root/PARENT).read_bytes()+b' ')
  with pytest.raises(ValueError, match='parent'):
    verify(root, original['motion_sha256'], trips)


def test_reject_invalid_motion_weights_and_missing_groups(tmp_path, model):
  path = tmp_path/CHILD
  model.export(path, 'a'*64)
  obj = json.loads(path.read_bytes())
  obj['hidden'][0][0][0] = 1.e8
  path.write_text(json.dumps(obj), encoding='utf-8')
  with pytest.raises(ValueError, match='parameters'):
    Motion.load(path, sha256(path.read_bytes()).hexdigest(), 'a'*64)
  with pytest.raises(ValueError, match='multiple trips'):
    fit_motion([trip(1), slow_trip(2)])
