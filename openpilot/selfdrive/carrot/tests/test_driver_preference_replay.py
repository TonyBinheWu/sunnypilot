import math

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.carrot.driver_preference.replay import collect, compare
from openpilot.selfdrive.carrot.driver_preference.samples import manual_runs


def events(*, active=False, lateral=False, stock=False, pedals=True, source='usbGpu', jump=False, offset=0):
  cp = log.Event.new_message(logMonoTime=10**9, valid=True)
  cp.init('carParams').carFingerprint = 'KIA_EV6'
  yield cp
  for n in range(220):
    t = n / 5
    v = 12.0 if t < 25 else max(0.0, 12.0 - (t - 25))
    a = -1.0 if 25 <= t < 37 else 0.0
    for key in ('modelV2', 'radarState', 'carControl', 'carState'):
      event = log.Event.new_message(logMonoTime=int((2 + t + offset) * 1e9), valid=True)
      m = event.init(key)
      if key == 'carControl':
        m.longActive = active
        m.latActive = lateral
      if key == 'carState':
        m.vEgo, m.aEgo, m.canValid, m.gearShifter = v, a, True, 'drive'
        m.gasPressed = pedals and t < 25.
        m.brakePressed = pedals and 25. <= t < 37.
        m.standstill = v == 0.
        m.cruiseState.enabled = stock
      if key == 'modelV2':
        m.actionModelId, m.actionModelSource = 'recorded-catalog-model', source
        m.action.desiredAcceleration = (-0.3 if t < 26 else -0.8) if a < 0 else 0.0
      if key == 'radarState':
        near = jump and 12.0 <= t < 12.6
        m.leadOne.status, m.leadOne.radarTrackId = True, 37 if near else 51
        m.leadOne.dRel = 4.0 if near else max(4.0, v * 1.8)
      yield event


def test_takeover_stock_and_short_range_target_switch():
  for options in ({'active': True}, {'lateral': True}, {'stock': True}, {'pedals': False}, {'source': 'unknown'}):
    assert not list(manual_runs(events(**options)))
  for source in ('internal', 'jetlink'):
    assert next(manual_runs(events(source=source)))[0].model_id == source + '/recorded-catalog-model'
  runs = list(manual_runs(events(jump=True)))
  assert not any(any(r.track == 37 for r in run) for run in runs)
  assert len(runs) == 2


def test_train_and_hold_out_recorded_trip(tmp_path):
  import zstandard

  def trip(name, count):
    files = []
    for i in range(count):
      segment = f'{name}--{i}'
      path = tmp_path / segment / 'rlog.zst'
      path.parent.mkdir()
      path.write_bytes(zstandard.compress(b''.join(e.to_bytes() for e in events(offset=60 * i))))
      files.append((segment, path))
    return collect(files)

  training, heldout = trip('train', 3), trip('heldout', 1)
  (result,) = compare(training, heldout, 'CPU')
  assert result['car'] == 'KIA_EV6' and result['trainStops'] == 3
  assert result['testStops'] == 1 and result['trainGaps'] >= 30
  assert result['gapActual'] == pytest.approx(1.8) and result['gapMAE'] < 0.04
  assert all(math.isfinite(w) for weights in result['weights'].values() for w in weights)
  (event,) = result['stopEvents']
  assert event['segment'] == 'heldout--0' and event['large'] < event['actual'] and event['assisted'] is not None
  assert event['stopTime'] == pytest.approx(37.0, abs=0.22)
  # A separate action model cannot inherit another model's fitted residual.
  mismatch = {('KIA_EV6', 'other'): next(iter(heldout.values()))}
  assert not compare(training, mismatch, 'CPU')[0]['weights']


def test_too_few_examples_never_produces_estimates():
  bucket = {'gaps': [(12.0, 1.5)], 'stops': []}
  (result,) = compare({('EV6', 'a'): bucket}, {('EV6', 'a'): bucket}, 'CPU')
  assert not result['weights'] and not result['stopEvents'] and 'gapMAE' not in result


def test_two_cars_of_same_model_keep_separate_private_profiles():
  from types import SimpleNamespace
  from openpilot.selfdrive.carrot.driver_preference.samples import vehicle_key
  cp = SimpleNamespace(carFingerprint='KIA_EV6', carVin='0' * 17)
  assert vehicle_key(cp) == 'KIA_EV6'
  cp.carVin = 'A' * 17
  first = vehicle_key(cp)
  assert cp.carVin not in first
  cp.carVin = 'B' * 17
  assert first != vehicle_key(cp) != 'KIA_EV6'


def test_incremental_learning_updates_while_driving_without_ignition_transition():
  from openpilot.selfdrive.carrot.driver_preference.online import OnlineLearner
  from openpilot.selfdrive.carrot.driver_preference.samples import observations, event_messages
  profiles = {}
  learner = OnlineLearner(profiles, 'KIA_EV6')
  for trip in range(4):
    learner.observe(None)
    for row in observations(event_messages(events(offset=trip*60))):
      learner.observe(row)
      if trip == 0 and row is not None and row.t >= 20:
        assert profiles['KIA_EV6'][row.model_id]['gaps'] > 0
  p = profiles['KIA_EV6']['recorded-catalog-model']
  assert p['gaps'] >= 40 and p['stops'] == 4
  assert p['lastGap']['actual'] == pytest.approx(1.8) and p['lastStop']['actual'] > p['lastStop']['large']
  assert 'assisted' in p['lastStop']
  assert p['scoredGaps'] == p['gaps'] - 30 and p['gapAbsError'] >= 0.
  assert p['scoredStops'] == 1
  before = p['gaps'], p['stops']
  for row in observations(event_messages(events(active=True))):
    learner.observe(row)
  assert before == (p['gaps'], p['stops'])


def test_hot_stale_or_late_model_suspends_online_work():
  from types import SimpleNamespace as NS
  from openpilot.selfdrive.carrot.driver_preference.online import spare_capacity
  class SM(dict):
    pass
  sm = SM(modelV2=NS(frameDropPerc=0., modelExecutionTime=.045), deviceState=NS(started=True, thermalStatus='green',
           cpuUsagePercent=[20, 10], memoryUsagePercent=50))
  sm.valid, sm.logMonoTime = dict.fromkeys(sm, True), dict.fromkeys(sm, 10**9)
  assert spare_capacity(sm, 1.1)
  for key, name, val in [('deviceState', 'started', False), ('deviceState', 'thermalStatus', 'red'), ('deviceState', 'cpuUsagePercent', [100]),
                         ('modelV2', 'frameDropPerc', 5.), ('modelV2', 'modelExecutionTime', .055)]:
    old = getattr(sm[key], name)
    setattr(sm[key], name, val)
    assert not spare_capacity(sm, 1.1)
    setattr(sm[key], name, old)
  assert not spare_capacity(sm, 1.3)
