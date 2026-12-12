from dataclasses import replace
import json
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from . import MODEL, SHA256
from .decoder import SHAPE, benchmark, decode, reference, verify_base
from .evaluation import Scorer, displacement, future_track
from .preview import Preview, travel
from .recording import Frame, Track, at_distance, frames, radar_tracks


def frame(i, **kw):
  t = 1_000_000_000 + i*50_000_000
  return replace(Frame(i+10, t, 10., False, .04, .3, -1.2, 2.2, .95, .11, t, -1, (), 31., 58.), **kw)


def test_exact_artifact_not_display_alias(tmp_path):
  catalog = Path(__file__).parents[3]/'openpilot/selfdrive/modeld/model_catalog/sunnypilot.json'
  entry = json.loads(catalog.read_bytes())[MODEL]
  assert entry['sha256'] == SHA256 and entry['big'] and 'ETCW Driving' in entry['name']
  path = tmp_path/'wrong.pkl'
  path.write_bytes(b'not the model')
  with pytest.raises(ValueError):
    verify_base(path)


@pytest.mark.parametrize('seed', range(8))
def test_decoder_parity_ownership_and_full_contract(seed):
  rng = np.random.default_rng(seed)
  packet = rng.normal(size=SHAPE).astype(np.float32) * (seed*4)
  before = packet.copy()
  packet.flags.writeable = False
  expected, actual = reference(packet), decode(packet)
  assert expected.keys() == actual.keys() and len(actual) == 21
  for key, value in actual.items():
    np.testing.assert_array_equal(value, expected[key], strict=True)
    assert not np.shares_memory(value, packet)
  np.testing.assert_array_equal(before, packet)


@pytest.mark.parametrize('index', [0, 529, 2020, 2069, -1])
@pytest.mark.parametrize('value', [np.inf, -np.inf, np.nan])
def test_corrupt_packet_including_state(index, value):
  packet = np.zeros(SHAPE, dtype=np.float32)
  packet[0, index] = value
  with pytest.raises(ValueError):
    decode(packet)


def test_reject_layout_and_run_benchmark():
  for value in (np.zeros(SHAPE), np.zeros((18452,), np.float32), np.zeros((2,18452), np.float32), None):
    with pytest.raises(ValueError):
      decode(value)
  result = benchmark(20)
  assert result['stock']['peak_traced_bytes'] > result['preview']['peak_traced_bytes']


@pytest.mark.parametrize('side', [-1, 1])
def test_curve_mirror_and_constant_slope(side):
  preview = Preview()
  for i in range(10):
    path = side*(.3+i*.005)
    f = frame(i, path=path, left=path+side*.12-1.7, right=path+side*.12+1.7)
    out = preview.observe(f)
    assert out.eligible == (i>=2)
    if out.eligible:
      assert out.lateral_16m == pytest.approx(path+side*.0144)
    assert abs(out.lateral_16m-path) <= .065
  assert preview.observe(None).lateral_16m is None
  assert not preview.observe(f).eligible


@pytest.mark.parametrize('invalid', [
  {'confidence': .74}, {'uncertainty': .4}, {'left': -3.}, {'path': float('nan')}, {'path': -1.},
  {'speed': 0.}, {'blocked': True}, {'yaw_rate': float('nan')}, {'yaw_rate': .35}])
def test_uncertain_frame_cancels_correction(invalid):
  preview = Preview()
  for i in range(3):
    preview.observe(frame(i))
  assert preview.observe(frame(3, **invalid)).lateral_16m is None
  assert not preview.observe(frame(4)).eligible


def test_reordered_skipped_and_duplicate_frames():
  p = Preview()
  for i in range(3):
    p.observe(frame(i))
  assert p.observe(frame(2)).lateral_16m is None
  assert not p.observe(frame(5)).eligible
  assert p.observe(frame(4)).lateral_16m is None
  assert not p.observe(frame(6)).eligible
  assert not p.observe(frame(7, eof=9_000_000_000)).eligible


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('speed', [3.8, 4.5, 6., 7.5])
def test_synthetic_motorcycle_size_through_crossing(side, speed):
  # Point tracks only. The class is a scenario description, never an inferred label.
  p = Preview()
  for i in range(3):
    t = Track(11, 14., side*(1.9+speed*.05*(2-i)), 0., -side*speed)
    out = p.observe(frame(i, tracks=(t,)))
    assert not out.crossing
    if i < 2:
      assert not out.transits
  (key, entry, exit_time), = out.transits
  assert key == 11 and 0 < entry < exit_time < 1
  assert entry == pytest.approx(.65/speed)
  assert exit_time == pytest.approx(3.15/speed)


@pytest.mark.parametrize('side', [-1, 1])
@pytest.mark.parametrize('fault', ['away', 'spike', 'parallel', 'repeat', 'id', 'missing', 'stale', 'turn', 'behind', 'takeover'])
def test_no_added_transit_for_ambiguous_motion(side, fault):
  p = Preview()
  for i in range(3):
    t = Track(11, 14., side*(2.4-.2*i), 0., -side*4.)
    if (fault == 'spike' and i < 2) or fault == 'parallel':
      t = t._replace(lateral_rate=0.)
    if fault == 'away':
      t = t._replace(lateral_rate=side*4.)
    if fault == 'id' and i == 2:
      t = t._replace(key=9)
    if fault == 'behind':
      t = t._replace(distance=-5.)
    f = frame(i, tracks=(t,), yaw_rate=.18 if fault=='turn' else .03, blocked=fault=='takeover')
    if fault == 'repeat':
      f = replace(f, radar_time=frame(0).radar_time)
    if fault == 'stale':
      f = replace(f, radar_time=f.eof-200_000_000)
    out = p.observe(None if fault == 'missing' and i == 1 else f)
    assert not out.transits


def test_urban_braking_and_no_reverse_extrapolation():
  p = Preview()
  assert travel(1., -4.) == pytest.approx(.125)
  for i in range(8):
    s = i*.05
    lead = Track(2, 13.-s*s, .2, -2*s, 0.)
    out = p.observe(frame(i, lead=2, tracks=(lead,)))
  assert 0 <= out.lead_gap_1s < lead.distance+lead.speed
  assert p.observe(frame(8, blocked=True, lead=2, tracks=(lead,))).lead_gap_1s is None
  assert p.observe(frame(9, lead=2, tracks=(lead,))).lead_gap_1s == lead.distance+lead.speed


def test_unknowns_not_counted_as_true_negatives():
  s = Scorer()
  lead = Track(11, 10., 2., 0., -.8)
  rows = [frame(i, tracks=(lead,)) for i in range(26)]
  for i in (0, 1):
    rows[i+12] = None
  s.segment(rows)
  assert s.report()['one_second_corridor']['preview']['f1'] is None
  assert not s.cross[0] and not s.cross[1]


def test_future_horizon_uses_same_track_and_interpolates():
  rows = [frame(i, speed=20., yaw_rate=0., tracks=(Track(2, 10.-i*.051, 2.-i*.051, -1., -1.),),
                radar_time=1_000_000_000+i*51_000_000) for i in range(27)]
  maps = [{t.key:t for t in row.tracks} for row in rows]
  assert future_track(rows, maps, 0, rows[0].tracks[0], same_lead=False) == pytest.approx((9.,1.,True))
  assert displacement(rows, 0) == pytest.approx(0.)
  maps[12] = {}
  assert future_track(rows, maps, 0, rows[0].tracks[0], same_lead=False) is None


def test_extraction_no_extrapolation_or_missing_sources():
  assert at_distance(NS(x=list(range(33)), y=[2.]*33)) == 2.
  for bad in ([0]*33, [1.], [i*.1 for i in range(33)], [0.,1.,.5]+list(range(3,33))):
    assert np.isnan(at_distance(NS(x=bad, y=[0.]*33)))
  assert radar_tracks(NS(liveTracksMonoTime=0), 100) == (0,-1,())
  assert list(frames([NS(which=lambda:'modelV2', modelV2=NS(), logMonoTime=100, valid=False)])) == [None]


def _scenario():
  from openpilot.cereal import log

  def message(key, time):
    event = log.Event.new_message()
    event.logMonoTime = time
    event.valid = True
    event.init(key)
    return event

  car = message('carState', 1_045_000_000)
  car.carState.gearShifter = 'drive'
  car.carState.canValid = True
  car.carState.vEgo = 12.
  future = message('carState', 1_060_000_000)
  future.carState.gearShifter = 'park'
  model = message('modelV2', 1_050_000_000)
  m = model.modelV2
  m.actionModelSource, m.actionModelId = 'usbGpu', MODEL
  m.frameId = m.frameIdExtra = 10
  m.timestampEof, m.modelExecutionTime = 1_000_000_000, .03
  m.laneLineProbs, m.laneLineStds = [.95]*4, [.1]*4
  m.position.x, m.position.y = list(range(33)), [.3]*33
  for j, line in enumerate(m.init('laneLines', 4)):
    line.x, line.y = list(range(33)), [(j-1.5)*3.5]*33
  return car, future, model


def test_future_car_does_not_leak_into_replay_and_recorded_raw_contract():
  car, future, model = _scenario()
  model.modelV2.rawPredictions = np.zeros(SHAPE, np.float32).tobytes()
  sample, = frames([car, future, model])
  assert sample.speed == 12 and sample.path == pytest.approx(.3)
  assert sample.left == -1.75 and sample.right == 1.75 and sample.decoded_raw
  model.modelV2.rawPredictions = b'wrong'
  with pytest.raises(ValueError):
    list(frames([car, model]))


@pytest.mark.parametrize(('key','value'), [
  ('actionModelId', MODEL+'-r2'), ('actionModelId', 'lat2v'), ('actionModelSource', 'internal'),
  ('actionModelSource','jetlink'), ('frameIdExtra',11), ('timestampEof',0), ('timestampEof',1_055_000_000),
  ('alpamayoQueryMonoTime',100), ('modelExecutionTime',float('nan')), ('modelExecutionTime', .2)])
def test_wrong_provenance_or_timing_cannot_join(key, value):
  car, _, model = _scenario()
  setattr(model.modelV2, key, value)
  assert list(frames([car, model])) == [None]


def test_crossing_between_frames_separate_from_one_second_endpoint():
  rows = [frame(i, tracks=(Track(7, 16., 2.4-i*.2, 0., -4.),)) for i in range(23)]
  s = Scorer()
  s.segment(rows)
  assert s.cross[0] == s.cross[1]
  assert s.swept[1]['tp'] > s.swept[0]['tp']
  assert s.swept[1]['fp'] == 0


def test_causality_and_history_bound():
  p = Preview()
  for i in range(1000):
    p.observe(frame(i, tracks=(Track(i//50, 16., .25, 0., 0.),)))
    assert len(p.history) == 1 and len(p.lanes) <= 3 and len(next(iter(p.history.values()))) <= 8
  p.observe(None)
  assert p.prev is None and not p.history and not p.lanes
