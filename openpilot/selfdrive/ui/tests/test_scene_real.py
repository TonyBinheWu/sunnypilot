import re
from types import SimpleNamespace as NS

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS, view_frame_from_device_frame
from openpilot.selfdrive.ui.onroad import scene_real as real

CAMERA = DEVICE_CAMERAS['mici', 'os04c10'].fcam


def rows(height=1.3):
  return real.camera_rows(view_frame_from_device_frame, CAMERA.intrinsics, CAMERA.width, CAMERA.height, height)


def place(matrix, *point):
  q = matrix @ (*point, 1.)
  return q[:2] / q[2]


def test_rows_take_the_road_to_its_place_in_the_picture():
  far, near, right, up = place(rows(), 1000, 0, 0), place(rows(), 10, 0, 0), place(rows(), 10, 2, 0), place(rows(), 10, 0, 1.3)
  np.testing.assert_allclose(far, (.5, .5), atol=.003)
  assert near[1] > far[1] and right[0] > near[0]
  np.testing.assert_allclose(near[1] - .5, 1.3 / 10 * CAMERA.focal_length / CAMERA.height, atol=1e-6)
  np.testing.assert_allclose(up[1], .5, atol=1e-6)


def test_vehicles_are_taken_out_the_farthest_first():
  boxes, distances = real.in_picture(rows(), [(12., 0., .9, 1.4, 3.8), (30., -3., .9, 1.4, 3.8), (-5., 0., .9, 1.4, 3.8), (15., 40., .9, 1.4, 3.8)])
  assert len(boxes) == 2 and distances[0] > distances[1]
  for (left, top, right, bottom), x, d in zip(boxes, (-3., 0.), (30., 12.), strict=True):
    u, v = place(rows(), d, x, .7)
    assert left < u < right and top < v < bottom
  many = [(8. + i * 4, 0., .9, 1.4, 3.8) for i in range(12)]
  assert len(real.in_picture(rows(), many)[0]) == real.BOXES
  assert max(real.in_picture(rows(), many)[1]) < 8 + 4 * real.BOXES  # the nearest count


def test_moving_keeps_the_place_in_the_world():
  road = real.RealRoad()
  for _ in range(100):
    road.move(10., np.pi / 2 / 10, .1)  # a quarter of a circle to the right
  radius = 10 / (np.pi / 2 / 10)
  np.testing.assert_allclose(road.where, (radius, radius), rtol=.01)
  np.testing.assert_allclose((road.heading, road.driven), (np.pi / 2, 100.), rtol=1e-6)


def model(left=-4., right=6., std=.1, bend=0.):
  x = np.linspace(0, 60, 33)
  line = lambda y: NS(x=x, y=y + bend * x**2)
  return NS(position=line(0.), roadEdges=[line(left), line(right)], roadEdgeStds=[std, std])


def test_sides_follow_the_edges_within_limits():
  sides = real.Sides()
  for _ in range(200):
    sides.update(model(bend=.004), .05)
  np.testing.assert_allclose((sides.left, sides.right, sides.bend), (-5.6, 7.6, .004), atol=.05)
  for _ in range(200):
    sides.update(model(-1., 40.), .05)
  np.testing.assert_allclose((sides.left, sides.right), (-real.BESIDE[0], real.BESIDE[1]), atol=.05)
  for _ in range(200):
    sides.update(model(std=5.), .05)
  np.testing.assert_allclose(-sides.left, sides.right, atol=.05)
  assert sides.right > real.BESIDE[0]


def test_a_busy_driving_model_ends_the_view_for_this_drive():
  guard = real.LoadGuard()
  assert not guard.update(1, 20., 0.) and not guard.update(1, 0., 2.) and not guard.update(1, 20., 2.5) and not guard.update(1, 20., 5.)
  assert guard.update(1, 20., 5.6) and guard.update(1, 0., 60.)
  assert not guard.update(2, 0., 61.) and not guard.update(2, None, 90.)


def test_the_shaders_only_use_uniforms_that_exist():
  source = open(real.__file__, encoding='utf-8').read()
  declared = {n for s in (real.VERTEX, real.PAINT, real.SHOW) for names in re.findall(r'uniform \w+ ([^;]+);', s) for n in re.findall(r'(\w+)(?:\[\d+\])?', names)}
  used = set(re.findall(r"_set\([\w.]+, '(\w+)'", source)) | set(re.findall(r"_place\(shader, '(\w+)'", source))
  assert used and used - declared == set()


def test_nothing_is_shown_without_pictures():
  road = real.RealRoad()
  assert not road.ready(1.)
  road.show, road.painted_at = object(), 1.
  assert road.ready(1.1) and not road.ready(1.01 + real.STALE)
  road.guard.blocked = True
  assert not road.ready(1.1)
  road.show = None
