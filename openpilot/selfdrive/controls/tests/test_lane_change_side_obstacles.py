from types import SimpleNamespace

import pytest

from openpilot.selfdrive.controls.lib.desire_lib.side_state import SideState
from openpilot.selfdrive.controls.lib.desire_lib.corner_traffic import CornerTraffic, supported


@pytest.mark.parametrize('side_sign', (1, -1))
def test_measured_corner_scans_block_only_target_side_and_require_continuous_clearance(side_sign):
  gate = CornerTraffic()
  errors = SimpleNamespace(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
  pt = SimpleNamespace(measured=True, radarSource='corner180', dRel=0., yRel=3.3*side_sign, vRel=5.)
  tracks = SimpleNamespace(errors=errors, points=[], displayPoints=[pt], cornerScanMonoTime=0)
  now = 1_000_000_000
  def scan():
    nonlocal now
    now += 50_000_000
    tracks.cornerScanMonoTime = now
    return gate.update(tracks, now, now, True)
  for _ in range(7):
    result = scan()
  assert result == (True, True)  # display-only objects cannot enter the driving gate
  tracks.points = [pt]
  index = int(side_sign < 0)
  result = scan()
  assert result[index] is False and result[1-index] is True
  tracks.points = []
  for _ in range(5):
    assert scan()[index] is False
  assert gate.update(tracks, now, now + 210_000_000, True) == (None, None)
  now += 210_000_000
  for _ in range(6):
    assert scan()[index] is None
    assert gate.update(tracks, now, now, True)[index] is None
  assert scan() == (True, True)
  errors.radarFault = True
  assert scan() == (None, None)


def test_corner_admission_uses_only_installed_and_enabled_scanners():
  from opendbc.car.hyundai.values import HyundaiExtFlags as F
  cp = SimpleNamespace(brand='hyundai', extFlags=F.CORNER_RADAR_OBJECTS_180)
  assert supported(cp, 1) and not supported(cp, 0)
  cp.extFlags = F.CORNER_RADAR_OBJECTS_235
  assert supported(cp, 1)
  cp.extFlags = F.CORNER_RADAR_OBJECTS_430
  assert not supported(cp, 1)
  cp.extFlags = 0
  assert not supported(cp, 1)


@pytest.mark.parametrize('side', [0, 1])
def test_two_distinct_closing_measurements_veto_before_the_vehicle_is_alongside(side):
  gate = CornerTraffic()
  errors = SimpleNamespace(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
  p = SimpleNamespace(measured=True, radarSource='corner235', trackId=12, dRel=10., yRel=(3., -3.)[side], vRel=-5.)
  tracks = SimpleNamespace(errors=errors, points=[], cornerScanMonoTime=0)
  def tick():
    tracks.cornerScanMonoTime += 50_000_000
    stamp = tracks.cornerScanMonoTime
    return gate.update(tracks, stamp, stamp, True)
  for _ in range(10):
    assert tick()[side] is not False
  tracks.points = [p]
  assert tick()[side] is True
  p.trackId, p.dRel = 13, 9.75
  assert tick()[side] is True
  stamp = tracks.cornerScanMonoTime
  assert gate.update(tracks, stamp+1, stamp+1, True)[side] is True
  p.dRel = 9.5
  result = tick()
  assert result[side] is False and result[1-side] is True
  p.vRel = 5.
  for _ in range(7):
    result = tick()
  assert result == (True, True)


def test_only_measured_verified_corner_tracks_block_and_a_partial_update_cannot_clear_them():
  gate = CornerTraffic()
  errors = SimpleNamespace(canError=False, radarFault=False, wrongConfig=False, radarUnavailableTemporary=False)
  def point(source, measured=True, x=0., y=3.):
    return SimpleNamespace(radarSource=source, measured=measured, dRel=x, yRel=y)
  ignored = [point('corner430'), point('frontRadar'), point('corner235', measured=False),
             point('corner180', y=7.), point('corner235', y=float('nan'))]
  tracks = SimpleNamespace(cornerScanMonoTime=0, errors=errors, points=ignored)
  start = 2_000_000_000
  assert gate.update(tracks, start, start, True) == (None, None)
  for i in range(8):
    stamp = start + i * 50_000_000
    tracks.cornerScanMonoTime = stamp
    allowed = gate.update(tracks, stamp, stamp, True)
  assert allowed == (True, True)
  tracks.points = [point('corner235', x=0.15, y=-3.4)]
  assert gate.update(tracks, stamp+1, stamp+1, True) == (True, False)
  tracks.points = []
  assert gate.update(tracks, stamp+2, stamp+2, True) == (True, False)
  assert gate.update(tracks, stamp+4, stamp+3, True) == (None, None)


def lead(d_rel: float, v_rel: float, v_ego: float, d_path: float = 2.0, track_id: int = 1):
  return SimpleNamespace(
    status=True,
    dRel=d_rel,
    vRel=v_rel,
    vLead=v_ego + v_rel,
    dPath=d_path,
    radarTrackId=track_id,
  )


def settle_clear(side: SideState, frames: int = 10):
  for _ in range(frames):
    side.update_obstacles(25.0, SimpleNamespace(status=False), False, False)


class TestLaneChangeSideObstacles:
  def test_blocks_closing_side_lead_by_ttc(self):
    side = SideState("left")
    settle_clear(side)

    side.update_obstacles(25.0, lead(20.0, -10.0, 25.0), False, False)

    assert side.side_object_detected

  def test_allows_side_lead_pulling_away_with_gap(self):
    side = SideState("left")
    settle_clear(side)

    side.update_obstacles(25.0, lead(20.0, 5.0, 25.0), False, False)

    assert not side.side_object_detected

  def test_blocks_close_side_lead_even_when_pulling_away(self):
    side = SideState("left")
    settle_clear(side)

    side.update_obstacles(25.0, lead(5.0, 5.0, 25.0), False, False)

    assert side.side_object_detected

  def test_receding_close_track_releases_bsd_hold_early(self):
    side = SideState("left")
    no_lead = SimpleNamespace(status=False)
    side.update_obstacles(25.0, no_lead, True, False)

    for frame in range(6):
      receding = lead(4.0 + frame * 0.45, 9.0, 25.0, track_id=1661)
      side.update_obstacles(25.0, no_lead, False, False, radar_objects=(receding,))
      if frame < 5:
        assert side.bsd_hold_counter > 0

    assert side.bsd_hold_counter == 0

  def test_far_receding_track_does_not_release_bsd_hold(self):
    side = SideState("left")
    no_lead = SimpleNamespace(status=False)
    side.update_obstacles(25.0, no_lead, True, False)

    for frame in range(10):
      far_track = lead(40.0 + frame * 0.5, 5.0, 25.0, track_id=1662)
      side.update_obstacles(25.0, no_lead, False, False, radar_objects=(far_track,))

    assert side.bsd_hold_counter > 0

  def test_changing_track_ids_do_not_release_bsd_hold(self):
    side = SideState("left")
    no_lead = SimpleNamespace(status=False)
    side.update_obstacles(25.0, no_lead, True, False)

    for frame in range(10):
      transient = lead(4.0 + frame * 0.1, 9.0, 25.0, track_id=1700 + frame)
      side.update_obstacles(25.0, no_lead, False, False, radar_objects=(transient,))

    assert side.bsd_hold_counter > 0

  def test_other_unsafe_track_prevents_early_release(self):
    side = SideState("left")
    no_lead = SimpleNamespace(status=False)
    side.update_obstacles(25.0, no_lead, True, False)

    for frame in range(10):
      receding = lead(4.0 + frame * 0.45, 9.0, 25.0, track_id=1661)
      closing = lead(8.0, -5.0, 25.0, track_id=1777)
      side.update_obstacles(25.0, no_lead, False, False, radar_objects=(receding, closing))

    assert side.bsd_hold_counter > 0

  def test_front_track_does_not_release_bsd_hold_early(self):
    side = SideState("left")
    no_lead = SimpleNamespace(status=False)
    side.update_obstacles(25.0, no_lead, True, False)

    for frame in range(10):
      front_track = lead(4.0 + frame * 0.45, 9.0, 25.0, track_id=46)
      side.update_obstacles(25.0, no_lead, False, False, radar_objects=(front_track,))

    assert side.bsd_hold_counter > 0

  def test_unsafe_corner_track_blocks_after_bsd_hold_expires(self):
    side = SideState("left")
    no_lead = SimpleNamespace(status=False)
    side.update_obstacles(25.0, no_lead, True, False)

    corner_track = lead(4.0, 0.0, 25.0, track_id=1661)
    for _ in range(45):
      side.update_obstacles(25.0, no_lead, False, False, radar_objects=(corner_track,))

    assert side.bsd_hold_counter == 0
    assert side.side_object_detected


class TestLaneChangeAvailabilityRelease:
  def test_legal_lane_color_releases_available_side(self):
    side = SideState("left")
    side.lane_available = True
    side.compute_lane_change_available(False, False)
    side.commit_last()

    side.compute_lane_change_available(True, False)

    assert side.lane_change_available
    assert side.lane_change_available_released

  def test_appearing_side_lane_releases_availability(self):
    side = SideState("left")
    side.compute_lane_change_available(True, False)
    side.commit_last()

    side.lane_available = True
    side.compute_lane_change_available(True, False)

    assert side.lane_change_available
    assert side.lane_change_available_released
