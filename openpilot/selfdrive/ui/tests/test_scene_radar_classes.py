from types import SimpleNamespace

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.onroad.scene_radar_classes import Point, RadarClasses, measured_points


def observation(kind, distance, lateral=1.):
  return (kind, distance + RADAR_TO_CAMERA, lateral, None)


@pytest.mark.parametrize('kind', ['person', 'motorcycle'])
def test_moving_occlusion_and_reacquisition(kind):
  memory = RadarClasses()
  for frame in range(31):
    t = frame * .1
    p = Point(20 - t * 4, 1., -4., t)
    key = 'frontRadar:3'
    # Two camera exposures only. The same radar ID moves throughout the gap.
    stamp = 0. if t < .6 else (1.5 if 1.5 <= t < 2.1 else None)
    rows = [observation(kind, 20-stamp*4)] if stamp is not None else []
    unbound, linked = memory.update(rows, stamp, {key:p}, t)
    assert unbound == []
    only, = linked
    assert only[:5] == (kind, p.d + RADAR_TO_CAMERA, p.y, None, key)


@pytest.mark.parametrize('case', ['missing', 'different_id', 'reused_id', 'time_gap', 'clock_rewind', 'other_sensor'])
def test_identity_loss_never_reassigns_previous_exposure(case):
  memory = RadarClasses()
  p = Point(12., 1., 0., 1.)
  rows = [observation('motorcycle', 12.)]
  key = 'frontRadar:5'
  assert memory.update(rows, 1., {key:p}, 1.)[1]
  if case == 'missing':
    assert memory.update([], None, {}, 1.05) == ([], [])
  stamp = {'time_gap':1.6,'clock_rewind':.9}.get(case, 1.1)
  latest = Point(22. if case == 'reused_id' else 12., 1., 0., stamp)
  k = {'different_id':'frontRadar:6','other_sensor':'corner235:5'}.get(case, key)
  assert memory.update(rows, 1., {k:latest}, stamp) == (rows, [])
  assert memory.update([], None, {k:latest}, stamp) == ([], [])


def test_class_expiry_ambiguity_and_observed_class_change():
  memory = RadarClasses()
  key = 'frontRadar:5'
  def points(t):
    return {key:Point(10., 1., 0., t)}
  a = observation('person', 10.)
  b = observation('motorcycle', 10.4)
  assert memory.update([a,b], 1., points(1.), 1.) == ([a,b], [])
  assert memory.update([a], 1.1, {**points(1.1),'frontRadar:6':Point(10.4,1.,0.,1.1)}, 1.1) == ([a], [])
  assert memory.update([a], 1.2, points(1.2), 1.2)[1]
  car = observation('car', 10.)
  assert [r[0] for r in memory.update([car], 1.3, points(1.3), 1.3)[1]] == ['car']
  assert memory.update([b], 2., points(2.), 2.)[1]
  for i in range(1,20):
    t = 2. + i/10
    assert memory.update([], None, points(t), t)[1]
  assert memory.update([], None, points(4.), 4.) == ([], [])


def test_crossing_people_keep_separate_ids_with_duplicate_sensor_reports():
  memory = RadarClasses()
  def points(t, a, b):
    return {'frontRadar:2':Point(12., a, 0., t),'corner235:102':Point(12.1, a+.05, 0., t),
            'frontRadar:3':Point(12., b, 0., t)}
  rows = [observation('person',12.,-1.5), observation('motorcycle',12.,1.5)]
  assert len(memory.update(rows, 1., points(1.,-1.5,1.5), 1.)[1]) == 2
  for i in range(1,9):
    t=1.+i*.1
    a,b=-1.5+i*.4,1.5-i*.4
    _, linked=memory.update([], None, points(t,a,b), t)
    assert {(p[0],p[2],p[4]) for p in linked} == {('person',a,'frontRadar:2'),('motorcycle',b,'frontRadar:3')}


def test_only_real_measured_ids_and_fresh_corner_scans():
  class Samples(dict):
    pass
  def pt(source, key=1, d=12., measured=True):
    return dict(radarSource=source,trackId=key,dRel=d,yRel=-1.,vRel=0.,measured=measured)
  data = log.Event.new_message().init('liveTracks')
  data.hasDisplayData, data.cornerScanMonoTime = True, 10_000_000_000
  data.displayPoints = [pt('corner235'),pt('frontRadar'),pt('scc'),pt('corner180',2,.1),pt('frontRadar',3,measured=False)]
  sm = Samples(carState=SimpleNamespace(canValid=True,canTimeout=False), liveTracks=data)
  sm.valid, sm.seen = dict.fromkeys(sm,True), dict.fromkeys(sm,True)
  sm.logMonoTime = dict.fromkeys(sm,10_000_000_000)
  assert set(measured_points(sm,10.1)) == {'frontRadar:1','corner235:1'}
  data.cornerScanMonoTime = 9_000_000_000
  assert set(measured_points(sm,10.1)) == {'frontRadar:1'}
  data.errors.canError = True
  assert not measured_points(sm,10.1)
  data.errors.canError = False
  assert not measured_points(sm,10.5)
  sm['carState'].canTimeout = True
  assert not measured_points(sm,10.1)

  # Radar state is also usable on platforms with identified measured leads
  # and no raw radar stream. A fault in an existing raw stream takes priority.
  sm['carState'].canTimeout = False
  radar = log.RadarState.new_message()
  radar.leadOne = dict(status=True, radar=True, radarTrackId=18, dRel=12., yRel=-1., vRel=0.)
  sm['radarState'] = radar
  sm.valid['radarState'] = sm.seen['radarState'] = True
  sm.logMonoTime['radarState'] = sm.logMonoTime['liveTracks']
  data.errors.canError = True
  assert not measured_points(sm,10.1)
  sm.seen['liveTracks'] = False
  assert set(measured_points(sm,10.1)) == {'radar:18'}
  radar.leadOne.radar = False
  assert not measured_points(sm,10.1)


@pytest.mark.parametrize('broken', [False, True])
def test_delayed_classification_uses_original_radar_scan(broken):
  tracker = RadarClasses()
  key = 'frontRadar:5'
  row = observation('bus', 20.)
  for n in range(13):
    stamp = 1 + n*.05
    points = {} if broken and n == 6 else {key: Point(20.-n*.4, 1., -8., stamp)}
    rows, linked = tracker.update([row] if n == 12 else [], 1. if n == 12 else None, points, stamp)
  if broken:
    assert rows == [row] and not linked
  else:
    assert not rows and linked[0][:5] == ('bus', pytest.approx(15.2+RADAR_TO_CAMERA), 1., None, key)


def test_a_rail_never_carries_the_class_of_the_car_beside_us():
  """At 104 km/h the car keeps its distance, reflections of the rail pass its place one after the other."""
  tracker = RadarClasses()
  for n in range(120):
    t = 1 + n * .05
    points = {f'frontRadar:{k}': Point(50. + k * 11 - 29 * (t - 1), -3.8, -29., t) for k in range(17) if 0 < 50. + k * 11 - 29 * (t - 1) < 60}
    row = observation('car', 20. + (n // 4 % 2) * 2, -3.5)
    exposure = 1 + n // 4 * .2
    rows, linked = tracker.update([row], exposure, points, t, 29.)
    assert rows == [row] and not linked


def test_a_stopped_car_gets_its_radar_after_both_came_closer():
  tracker, first = RadarClasses(), None
  for n in range(40):
    t = 1 + n * .05
    d = 60. - 20 * (t - 1)
    exposure = 1 + n // 4 * .2
    _, linked = tracker.update([observation('car', 60. - 20 * (exposure - 1), 0.)], exposure, {'frontRadar:5': Point(d, 0., -20., t)}, t, 20.)
    if linked and first is None:
      first = t
    assert first is None or linked[0][1] == pytest.approx(d + RADAR_TO_CAMERA)
  assert first is not None and first <= 1.45
