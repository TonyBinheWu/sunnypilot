from types import SimpleNamespace as Obj

import pytest

from openpilot.selfdrive.ui.side_handover import HOLD, HOLD_WARNED, SideHandover, gather

DT = .05


def drive(rel, *, start, front=8., rear=-3., kind='motorcycle', warned=(False, False), v_ego=20., y=3.4, seconds=6., side=None, camera=False, dt=DT):
  """One vehicle passes at a constant speed. Seen ahead of front and behind rear. Returns (time, true place, rows)."""
  side, result = side or SideHandover(), []
  shown = None
  for i in range(int(seconds / dt)):
    d = start + rel * i * dt
    if not camera or i % 10 == 0:
      shown = d
    rows = [(kind, shown, y, None)] if d >= front else [(None, d, y, None)] if d <= rear else []
    result.append((i * dt, d, side.update(rows, v_ego, warned, 100. + i * dt)))
  return result


@pytest.mark.parametrize('rel,start', [(-5., 20.), (5., -15.)])
@pytest.mark.parametrize('y', [-3.4, 3.4])
def test_a_passing_vehicle_stays_visible_in_the_gap(rel, start, y):
  rows = [(d, out) for _, d, out in drive(rel, start=start, y=y) if -2.5 < d < 7.]
  assert len(rows) > 20 and all(len(out) == 1 for _, out in rows)
  assert all(abs(out[0][1] - d) < .8 and out[0][2] == y and not out[0][5] for d, out in rows)


def test_the_class_moves_along_to_the_rear_radar():
  out = [(d, rows) for _, d, rows in drive(-5., start=20.) if d < -4.]
  assert out and all([row[0] for row in rows] == ['motorcycle'] and rows[0][5] and rows[0][1] == d for d, rows in out)
  # Coming from behind nothing has recognized it yet.
  assert all(row[0] == 'car' for _, _, rows in drive(5., start=-15.) for row in rows)


def test_slow_camera_pictures_give_a_usable_speed():
  rows = [(d, out) for _, d, out in drive(-4., start=26., camera=True, seconds=8.) if -2. < d < 6.]
  assert rows and all(len(out) == 1 and abs(out[0][1] - d) < 2.5 for d, out in rows)


@pytest.mark.parametrize('warned,limit', [((False, False), HOLD), ((True, False), HOLD), ((False, True), HOLD_WARNED)])
def test_it_ends_without_a_measurement(warned, limit):
  side = SideHandover()
  for i in range(200):
    rows = side.update([('car', 9. - .05 * i, 3., None)] if i < 40 else [], 20., warned, 100. + i * DT)
    assert bool(rows) == (i * DT > 39 * DT + 1e-6 and i * DT < 39 * DT + limit - 1e-6)


def test_nothing_is_invented():
  parked = drive(-20., start=60., seconds=5.)       # stands while we pass at 20 m/s
  assert not any(rows for *_, rows in parked)
  side = SideHandover()  # pulls away again after its last measurement, or falls back behind us
  for start, v in ((5., 3.), (-3., -3.)):
    for i in range(60):
      rows = side.update([('car', start + v * i * DT, 3., None)] if i < 20 else [], 20., (False, False), 100. + i * DT)
      assert not any(not r[5] for r in rows)
  side = SideHandover()
  for i in range(30):
    assert side.update([('car', 9., 0., None)], 20., (True, True), 100. + i * DT) is not None
  brief = SideHandover()
  brief.update([('car', 8., 3., None)], 20., (False, False), 100.)
  brief.update([('car', 7.8, 3., None)], 20., (False, False), 100.05)
  assert brief.update([], 20., (False, True), 100.3) == []  # seen for a moment only
  assert SideHandover().update([], 20., (True, True), 100.) == []  # a warning alone has no place


def test_our_own_braking_and_oncoming_traffic():
  side, v = SideHandover(), 15.
  d = 14.
  for i in range(90):
    v = max(v - 6. * DT, 10.) if i > 20 else v
    d += (12. - v) * DT
    rows = side.update([(None, d, 3., 12.)] if i < 24 else [], v, (False, False), 100. + i * DT)
    assert all(abs(r[1] - d) < .1 for r in rows)
  oncoming = SideHandover()
  for i in range(40):
    rows = oncoming.update([(None, 30. - 1. * i, -3., -10.)] if i < 22 else [], 10., (False, False), 100. + i * DT)
    assert rows == []


def test_the_roadside_is_not_continued():
  assert not any(rows for *_, rows in drive(-5., start=20., y=4.9, rear=-99.))


def test_two_vehicles_in_one_lane_stay_two():
  side = SideHandover()
  for i in range(60):
    a, b = 12. - .25 * i, 22. - .25 * i
    rows = side.update([('car', d, 3., None) for d in (a, b) if d > 8 or d < -3], 20., (False, False), 100. + i * DT)
    seen = sorted([d for d in (a, b) if d > 8 or d < -3] + [r[1] for r in rows if not r[5]])
    assert len(seen) == 2 and all(abs(x - y) < 1. for x, y in zip(seen, sorted((a, b)), strict=True)), i


def test_a_car_with_front_corner_radars_needs_none():
  side = SideHandover()
  tracks = Obj(hasDisplayData=False, points=[Obj(radarSource='corner180')], displayPoints=[])
  assert side.front_corners(tracks, 10.) and side.front_corners(None, 39.) and not side.front_corners(None, 41.)
  side.update([('car', 9., 3., None)], 20., (False, False), 50.)
  assert side.update([], 20., (True, True), 50.1, front_corners=True) == [] and not side.tracks


def test_gather_counts_each_vehicle_once():
  def lead(track, d, y):
    return Obj(status=True, radar=True, radarTrackId=track, dRel=d, yRel=y, vLead=18.)
  none = Obj(status=False)
  errors = Obj(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
  radar = Obj(leadOne=none, leadTwo=none, leadsLeft=[lead(1, 10., 3.2), lead(2, 15., 3.)], leadsRight=[lead(3, 9., -4.)], radarErrors=errors)
  car = Obj(displayRearLeftDistance=8., displayRearLeftLateral=3.2)
  rows = gather([('truck', 11.52, -3.1, None), ('person', 9., 3., None)], radar, {3}, [(-8.4, -3.4), (-15., 3.3)], car)
  assert rows == [('truck', 10., -3.1, 18.), (None, 15., -3., 18.), (None, -8.4, -3.4, None), (None, -15., 3.3, None)]
  errors.canError = True
  assert len(gather([], radar, (), (), car)) == 1
