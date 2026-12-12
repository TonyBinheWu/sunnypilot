import numpy as np
import pytest
import zstandard

from openpilot.cereal import log
from ..etcw_tw import MODEL
from .metrics import Stats, phases, reversals, roads, runs, steering, surface
from .network import forward, sensitivity
from .recording import Capture, align
from .replay import match, score, segment


def event(kind, t):
  msg = log.Event.new_message()
  msg.valid = True
  msg.logMonoTime = t
  msg.init(kind)
  return msg


def simulated():
  start = 10**9
  msg = event('carParams', start-1)
  cp = msg.carParams
  cp.carFingerprint, cp.steerControlType, cp.steerActuatorDelay = 'KIA_EV6', 'torque', .1
  cp.lateralTuning.init('torque').useSteeringAngle = True
  yield msg
  sample = [20.] + [0.]*17
  ff = float(forward([sample])[0])
  for i in range(100):
    t = start+i*50_000_000
    pose = event('livePose', t-2)
    p = pose.livePose
    p.inputsOK = p.sensorsOK = p.angularVelocityDevice.valid = True
    p.angularVelocityDevice.z = .04 if 12 <= i < 70 else 0.
    yield pose
    lp = event('liveParameters', t-1)
    lp.liveParameters.valid = True
    yield lp
    for j in range(5):
      car = event('carState', t+j*10_000_000)
      c = car.carState
      c.canValid, c.gearShifter, c.vEgo = True, 'drive', 20.
      yield car
      if not j:
        msg = event('modelV2', t+1)
        m = msg.modelV2
        m.frameId = m.frameIdExtra = i+1
        m.actionModelSource, m.actionModelId = 'usbGpu', MODEL
        m.timestampEof, m.modelExecutionTime = t-50_000_000, .03
        m.laneLineProbs, m.laneLineStds = [.95]*4, [.1]*4
        m.position.x, m.position.y = list(range(33)), [.2]*33
        m.orientation.x = m.orientation.y = m.acceleration.y = [0.]*33
        for k, line in enumerate(m.init('laneLines', 4)):
          line.x, line.y = list(range(33)), [(k-1.5)*3.5]*33
        yield msg
      ctrl = event('controlsState', t+1_000_000+j*10_000_000)
      ctrl.controlsState.lateralPlanMonoTime = t+1
      s = ctrl.controlsState.lateralControlState.init('torqueState')
      s.active, s.nnffMode, s.nnffFrameId = True, 'full', i+1
      s.nnffStageNs, s.nnffCalls, s.nnffFeedforward = 500_000, 3, ff
      if not j and i % 2 == 0:
        s.nnLog = sample
      yield ctrl


def test_end_to_end_recording(tmp_path):
  path = tmp_path/'offline.zst'
  path.write_bytes(zstandard.ZstdCompressor().compress(b''.join(e.to_bytes() for e in simulated())))
  result = segment(path).report()
  counts, metrics = result['counts'], result['metrics']
  assert counts['observed_full_matched'] == counts['qualified_controls'] == 500
  assert counts['inferences'] == 1500 and counts['complete_curves'] == 1
  assert metrics['trace.abs_ff_replay_error']['n'] == 50
  assert metrics['trace.abs_ff_replay_error']['p95'] < 1e-6
  assert 30 < metrics['trace.abs_delta_ff']['n'] <= 50
  assert counts['joint_pairs'] > 50
  for k in ('entry', 'middle', 'exit'):
    assert metrics[k+'.tw_cm']['n'] == metrics[k+'.etcw_cm']['n'] > 10
    assert metrics[k+'.abs_delta_ff']['n'] == metrics[k+'.joint_tw_cm']['n']


@pytest.mark.parametrize('bad', ['override', 'stale', 'invalid', 'wrong_frame', 'bad_can', 'mode', 'source', 'no_profile'])
def test_faults_never_fill_in_joint_frames(bad):
  def corrupt():
    for e in simulated():
      key = e.which()
      if key == 'carParams' and bad == 'no_profile':
        continue
      if key == 'carState':
        e.carState.steeringPressed = bad == 'override'
        e.carState.canValid = bad != 'bad_can'
      if key == 'modelV2' and bad == 'source':
        e.modelV2.actionModelId = MODEL+'-r2'
      if key == 'controlsState':
        if bad == 'stale':
          e.controlsState.lateralPlanMonoTime -= 100_000_000
        if bad == 'invalid':
          e.valid = False
        if bad == 'wrong_frame':
          e.controlsState.lateralControlState.torqueState.nnffFrameId += 1
        if bad == 'mode':
          e.controlsState.lateralControlState.torqueState.nnffCalls = 1
      yield e

  result = score(Capture().extract(corrupt()))
  assert not result.counts['qualified_controls'] and not result.counts['joint_pairs']
  assert 'all.etcw_cm' not in result.values


def test_profile_and_time_bounds():
  cp = next(simulated())
  cp.carParams.carFingerprint = 'KIA_EV9'
  with pytest.raises(ValueError, match='KIA_EV6'):
    Capture().extract([cp])
  times = np.array([9, 10, 14, 15, 20])
  np.testing.assert_equal(align(times, [(10, 1), (20, 3)], 5).ravel(), [np.nan, 1, 1, np.nan, 3])
  with pytest.raises(ValueError):
    align(times, [(10, 1), (10, 2)], 5)
  _, accepted = match(np.array([9, 10, 11, 100000010]), np.array([10, 10, 9, 10]), np.array([10]))
  assert accepted.tolist() == [False, True, False, False]
  assert list(runs(np.ones(5, bool), np.array([5, 6, 6, 10, 11]), 2)) == [(0, 2), (2, 3), (3, 5)]


@pytest.mark.parametrize('sign', [-1, 1])
def test_phases_require_complete_turn(sign):
  t = np.arange(50)*50_000_000
  ids = np.arange(50)
  yaw = np.zeros(50)
  yaw[5:44] = sign*.04
  valid = np.ones(50, bool)
  p, n = phases(t, ids, yaw, valid)
  assert n == 1 and np.bincount(p).tolist() == [11, 13, 13, 13]
  valid[21] = False
  assert phases(t, ids, yaw, valid)[1] == 0
  valid[:] = True
  ids[32] -= 1
  assert phases(t, ids, yaw, valid)[1] == 0
  assert phases(t, np.arange(50), np.full(50, .04), valid)[1] == 0


def test_wheel_metrics_are_gap_safe_and_detrended():
  t = np.arange(501)*10_000_000
  valid = np.ones(501, bool)
  zero = np.zeros(501)
  stats = Stats()
  steering(stats, t, valid, zero+25, zero, t*1e-9, zero, zero, zero, zero)
  assert len(stats.values['straight.rms_deg']) == 2 and max(stats.values['straight.rms_deg']) < 1e-10
  assert reversals([0., .2, -.05, .1], .3) == 0
  assert reversals([0., 1., .9, -1., .4], 1.) == 2
  valid[250] = False
  step = (t > t[250]).astype(float)
  steering(stats, t, valid, zero+5, zero, step, zero, zero, step, step)
  assert max(stats.values['slow.abs_command_step']) == 0
  assert stats.counts['slow_intervals'] == 2


def test_vertical_shocks_and_bank_are_proxies():
  assert surface(np.full(100, -9.81)) == 'quiet'
  assert surface(np.r_[4., np.zeros(99)]) == 'impact'
  assert surface(np.tile([-1., 1.], 50)) == 'rough'
  stats = Stats()
  t = np.arange(201)*10_000_000
  x = np.ones(len(t))
  roads(stats, t, x.astype(bool), x*15, x*.04, x*.1, x, [(20, -9), (19, -10)])
  assert 'quiet.accel_error' not in stats.values and stats.counts['vertical_clock_rejected'] == 1
  assert len(stats.values['large_roll.accel_error']) == len(t)


def test_joint_is_one_variable_and_does_not_mutate_inputs():
  x = np.zeros((3, 18))
  x[:, 0] = [20, 20, 5]
  offsets = np.tile([.6, .9, 1.3, 1.8], (3, 1))
  before = x.copy()
  mask, a, b = sensitivity(x, np.zeros(3), np.array([0., .04, .05]), offsets)
  np.testing.assert_array_equal(x, before)
  assert mask.tolist() == [True, True, False] and a[0] == b[0]
  before[1, 8] = 400*.08/(16**2+.04**2)
  np.testing.assert_allclose(b, forward(before[:2]), atol=1e-6)
  with pytest.raises(ValueError):
    forward(np.full((3, 18), np.nan))
