import math
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad.scene_flow import CrossingFlow
from openpilot.selfdrive.ui.onroad.scene_objects import Lens, LensFrame, combine


SIZE = 640, 360
FOCAL = 480
HEIGHT = 1.6
INTRINSICS = np.array([[FOCAL, 0, SIZE[0] / 2], [0, FOCAL, SIZE[1] / 2], [0, 0, 1]])
INVERSE = np.linalg.inv(INTRINSICS @ np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]]))
TEXTURE = np.random.default_rng(7).integers(15, 235, (60, 60, 3), dtype=np.uint8)


def picture(kind, fid, forward, side, *, ego=(0.0, 0.0)):
  w, h = SIZE
  bottom = round(h / 2 + FOCAL * HEIGHT / forward)
  center = round(w / 2 + FOCAL * side / forward)
  extent = round(1.5 * FOCAL / forward)
  x, y = center - extent // 2, bottom - extent
  image = np.full((h, w, 3), 25, dtype=np.uint8)
  image[y:bottom, x : x + extent] = cv2.resize(TEXTURE, (extent, extent))
  box = (x / w, y / h, extent / w, extent / h)
  frame = LensFrame('road', fid, fid * 100_000_000, fid * 0.1, image, SIZE, INVERSE, (0, 0, 0, HEIGHT), FOCAL, ego)
  return frame, SimpleNamespace(detect=lambda _: [(kind, box)])


@pytest.mark.parametrize('kind', ['car', 'motorcycle', 'person'])
@pytest.mark.parametrize('side', [-0.9, 0.9])
@pytest.mark.parametrize('interval', [3, 6, 8])
def test_two_observed_textured_surfaces_resolve_crossing_at_normal_and_reduced_cadence(kind, side, interval):
  lens = Lens('road', None)
  initial, _ = lens.classify(*picture(kind, 10, 12.0, 0.0))
  assert initial[0][3] is None
  next_objects, _ = lens.classify(*picture(kind, 10 + interval, 12.0, side))
  assert next_objects[0][0] == kind
  assert next_objects[0][3] == pytest.approx(math.copysign(math.pi / 2, side), abs=0.14)


def test_lost_ego_stale_frames_and_cold_reappearance_clear_visual_motion():
  lens = Lens('road', None)
  for fid, side, speed in [(10, 0.0, (0.0, 0.0)), (13, 0.8, None), (16, 1.6, (0.0, 0.0)), (26, 2.4, (0.0, 0.0))]:
    rows, _ = lens.classify(*picture('car', fid, 12, side, ego=speed))
    assert rows[0][3] is None
  frame, _ = picture('car', 29, 12, 3.2)
  empty, _ = lens.classify(frame, SimpleNamespace(detect=lambda _: []))
  assert empty == []
  rows, _ = lens.classify(*picture('car', 32, 12, 4.0))
  assert rows[0][3] is None


@pytest.mark.parametrize('boot_step_ns', [0, -300_000_000, 510_000_000, 60_300_000_000])
def test_camera_and_monotonic_clock_discontinuity_discards_both_motion_histories(boot_step_ns):
  lens = Lens('road', None)
  for fid, side in [(10, 0.0), (13, 0.7), (16, 1.4), (19, 2.1)]:
    rows, _ = lens.classify(*picture('car', fid, 12.0, side))
  assert rows[0][3] is not None
  resumed, boxes = picture('car', 22, 12.0, 2.8)
  resumed.boot_eof = 1_900_000_000 + boot_step_ns
  assert lens.classify(resumed, boxes)[0][0][3] is None
  assert len(lens.tracker.tracks[0].samples) == len(lens.flow.surfaces[0].history) == 1
  next_frame, boxes = picture('car', 25, 12.0, 3.5)
  next_frame.boot_eof = resumed.boot_eof + 300_000_000
  assert lens.classify(next_frame, boxes)[0][0][3] == pytest.approx(math.pi / 2, abs=0.14)


def test_ego_approaching_stationary_textured_car_does_not_get_crossing_arrow():
  lens = Lens('road', None)
  for fid in (0, 3, 6, 9, 12, 15, 18):
    rows, _ = lens.classify(*picture('car', fid, 22.0 - fid * 0.35, 2.0, ego=(3.5, 0.0)))
    assert rows[0][3] is None


@pytest.mark.parametrize('sign', [-1, 1])
def test_fast_crossing_after_a_long_camera_interval_needs_measured_surface_motion(sign):
  for textured in (False, True):
    lens = Lens('road', None)
    for fid, side in ((0, -2.6 * sign), (6, 2.6 * sign)):
      frame, detector = picture('motorcycle', fid, 12, side)
      if not textured:
        frame.image.fill(35)
      rows, _ = lens.classify(frame, detector)
    if textured:
      assert rows[0][3] == pytest.approx(sign * math.pi / 2, abs=0.15)
    else:
      assert rows[0][3] is None


def test_only_mutually_unique_overlapping_views_share_a_heading():
  def packets(road, wide):
    def observation(name, items):
      return SimpleNamespace(name=name, frame=5, boot_eof=500_000_000, stamp=0.5), items, {}

    return combine([observation('road', road), observation('wide', wide)])['objects']

  road = [('car', 19.0, -1.0, None)]
  wide = [('car', 19.4, -0.8, math.pi / 2)]
  assert packets(road, wide) == [('car', 19.0, -1.0, math.pi / 2)]
  assert packets([('bus', 19.0, -1.0, None)], [('van', 19.4, -0.8, math.pi / 2)]) == [('van', 19.0, -1.0, math.pi / 2)]
  assert packets([('car', 19.0, -1.0, -math.pi / 2)], wide)[0][3] is None
  assert packets(road, wide + [('car', 19.3, -0.7, math.pi / 2)])[0][3] is None
  assert all(row[3] is None for row in packets(road + [('car', 19.2, -0.6, None)], wide))


def test_ambiguous_identity_and_looming_ground_contact_veto_single_lens_fallback():
  flow = CrossingFlow()
  frame, _ = picture('car', 0, 12, 0, ego=(6.0, 0.0))
  frame.image.fill(35)
  flow.update(frame, [(0.55, 0.45, 0.15, 0.25)], [('car', 11.6, 3.6, None)])
  frame.stamp = 0.6
  rows = flow.update(frame, [(0.56, 0.45, 0.24, 0.40)], [('car', 7.2, 3.4, -2.95)])
  assert rows == [('car', 7.2, 3.4, None)]
  flow.clear()
  frame.stamp, frame.ego = 0.0, (0.0, 0.0)
  flow.update(frame, [(0.4, 0.4, 0.1, 0.2), (0.42, 0.4, 0.1, 0.2)], [('person', 13.0, -1.0, None), ('person', 14.0, -0.8, None)])
  frame.stamp = 0.6
  assert flow.update(frame, [(0.41, 0.4, 0.1, 0.2)], [('person', 13.1, -0.9, 0.75)])[0][3] is None
