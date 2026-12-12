"""Synthetic training and wire tests only. No vehicle data or network downloads."""
import json

import numpy as np
import pytest

from .learning_data import COMMAND, FRAME, MOTION, RUN, WIDTH, labels, pairs
from .residual import HIDDEN, LIMITS, Residual, baseline, differences, features, fit, gradient, remove_offset
from .test_replay_nnff import event, simulated
from .train import experiment
from .verify import verify


def recording(fault=None):
  msg = event('initData', 10)
  config = [('NNFF', b'1'), ('LateralTorqueCustom', b'1'), ('LateralTorqueKf', b'90' if fault == 'gain' else b'100')]
  for item, (key, value) in zip(msg.initData.params.init('entries', 3), config, strict=True):
    item.key, item.value = key, value
  yield msg
  for e in simulated():
    k = e.which()
    if k == 'controlsState':
      state = e.controlsState.lateralControlState.torqueState
      state.saturated = fault == 'saturation'
      if fault == 'mode':
        state.nnffMode = 'conventional'
      if fault == 'frame':
        state.nnffFrameId += 1
    if k == 'carState' and fault == 'override':
      e.carState.steeringPressed = True
    if k == 'livePose' and fault == 'future' and e.logMonoTime > 4_000_000_000:
      e.livePose.angularVelocityDevice.z = -.07
    yield e
    if k == 'controlsState':
      m = event('carOutput', e.logMonoTime+1)
      m.carOutput.actuatorsOutput.torque = -.125
      m.valid = fault != 'output'
      yield m


@pytest.mark.parametrize('fault', ['saturation', 'frame', 'mode', 'override', 'gain', 'output'])
def test_bad_samples_do_not_train(fault):
  rows = pairs(recording(fault))
  assert not len(differences(rows)[0])


def test_causal_features_and_future_labels():
  a, b = pairs(recording()), pairs(recording('future'))
  assert len(a) == len(b) == 93
  assert np.isnan(a[-6:, MOTION]).all()
  np.testing.assert_allclose(a[:, COMMAND], .125)
  assert a[0, MOTION] == pytest.approx(.8)
  assert np.any(a[:-6, MOTION] != b[:-6, MOTION])
  np.testing.assert_array_equal(a[:, :18], b[:, :18])
  a[:30, RUN] += 7
  start, end = differences(a)
  assert np.all(a[start, RUN] == a[end, RUN])
  assert np.all(a[end, FRAME]-a[start, FRAME] == 6)


def test_command_clock_and_nan_boundaries():
  ns = 1_000_000
  out = labels(np.array([0, 30, 80])*ns, [(9*ns, .9), (10*ns, .2), (30*ns, .6), (40*ns, .3), (45*ns, np.nan)])
  np.testing.assert_allclose(out, [.4, np.nan, np.nan])
  with pytest.raises(ValueError, match='unordered'):
    labels(np.array([1]), [(2, .2), (2, .2)])


def trip(i):
  rng = np.random.default_rng(i)
  t = np.linspace(0, 20, 250)
  rows = np.zeros((len(t), WIDTH))
  x = rows[:, :18]
  x[:, 0] = 20+np.sin(t)
  x[:, 1:] = rng.normal(0., .015, (len(t), 17))
  x[:, 1] = .3*np.sin(t)
  y = baseline(x)
  rows[:, COMMAND] = y[:, 0]+.005*np.tanh(50*x[:, 3])
  rows[:, MOTION] = y[:, 1]+.1*np.tanh(3*x[:, 1])
  rows[:, FRAME] = np.arange(len(t))
  rows[:, RUN] = i
  return rows


def test_gradient_matches_finite_difference():
  rng = np.random.default_rng(1729)
  za, zb = rng.normal(size=(2, 20, 34))
  target = rng.normal(size=(20, 2))*[.01, .04]
  weights = rng.uniform(.4, 1.2, size=(20, 1))
  h = rng.normal(0, .05, (34, HIDDEN))
  o = rng.normal(0, .05, (HIDDEN, 2))
  args = za, zb, target, weights, h, o
  _, dh, do = gradient(*args)
  for param, grad, index in ((h, dh, (2, 11)), (o, do, (3, 1)), (o, do, (21, 0))):
    original = param[index]
    param[index] = original+1.e-6
    plus = gradient(*args)[0]
    param[index] = original-1.e-6
    minus = gradient(*args)[0]
    param[index] = original
    assert grad[index] == pytest.approx((plus-minus)/2.e-6, abs=1.e-8)


def test_bounds_symmetry_prefix_and_reset():
  model, _, _ = fit([trip(0), trip(1)], trip(2), epochs=4)
  data = trip(3)
  x = data[:, :18]
  assert np.any(model.head)
  mirrored = x.copy()
  mirrored[:, 1:] *= -1
  delta = model.delta(x)
  np.testing.assert_allclose(model.delta(mirrored), -delta, atol=1.e-12)
  def predict(r):
    return model.predict(r[:, :18], r[:, FRAME], r[:, RUN])
  expected = predict(data)
  assert np.all(abs(expected-baseline(x)) <= LIMITS+1.e-12)
  np.testing.assert_allclose(predict(data[:93]), expected[:93], atol=1.e-6)
  data[100:, RUN] += 1
  data[150:, FRAME] += 1
  assert np.all(remove_offset(delta, data[:, FRAME], data[:, RUN])[[0, 100, 150], 0] == 0)
  data[:, COMMAND:MOTION+1] = np.nan
  np.testing.assert_allclose(predict(data)[:, 1], expected[:, 1])
  with pytest.raises(ValueError):
    features(np.full((2, 18), np.nan))
  with pytest.raises(ValueError):
    features(np.zeros((2, 18)))


def test_test_trips_cannot_select_or_change_weights(tmp_path):
  trips = [trip(i) for i in range(5)]
  a = experiment(trips, tmp_path/'a', cross_validation=True)
  assert sorted(f['test'] for f in a['folds']) == list(range(5))
  assert all(f['test'] != f['validation'] for f in a['folds'])
  trips[-1][:, COMMAND] += .2
  trips[-2][:, MOTION] -= .5
  b = experiment(trips, tmp_path/'b')
  assert a['candidate_sha256'] == b['candidate_sha256'] and a['epoch'] == b['epoch']
  assert a['test'] != b['test']
  assert a['test']['all']['motion']['network']['mae'] < a['test']['all']['motion']['base']['mae']
  with pytest.raises(ValueError, match='overlapping'):
    experiment([*trips[:-1], trips[0]], tmp_path/'bad')
  with pytest.raises(FileExistsError):
    experiment(trips, tmp_path/'a')
  path = tmp_path/'a/ev6-research.shadow.json'
  # Verification must read a frozen artifact and reproduce metrics without fitting.
  replay = verify(path, a['candidate_sha256'], [trip(3), trip(4)])
  for name in ('change', 'motion', 'level'):
    assert replay['scores']['all'][name]['network'] == a['test']['all'][name]['network']
  assert 'slow.insufficient' in replay['findings']
  payload = json.loads(path.read_bytes())
  assert set(payload) == {'base', 'format', 'head', 'hidden'}
  path.write_bytes(path.read_bytes()+b' ')
  with pytest.raises(ValueError, match='digest'):
    Residual.load(path, a['candidate_sha256'])
