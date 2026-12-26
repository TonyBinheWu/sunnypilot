from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_ground as ground


def to_screen(x, z, h):
  scale = 740 / (z + 8.)
  return 435 + x * scale, 200 + (4 - h) * scale


def edge(y, stds=None):
  x = np.linspace(0, 100, 33)
  return NS(x=x, y=np.full(33, float(y)))


def quads(glow):
  for rows in glow.strips:
    for (_, _, _, p, q), (_, _, _, r, s) in zip(rows, rows[1:], strict=False):
      yield p, r, s, q


@pytest.mark.parametrize('side', (-1, 1))
def test_ground_lies_outside_the_edge_and_every_quad_is_drawn(side):
  glow = ground.ground(edge(side * 4.), side, 1., -7., -8., to_screen, 0x808080, 0xFFFFFF)
  for corners in quads(glow):
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(corners, (*corners[1:], corners[0]), strict=True))
    assert area <= 1e-6, 'the renderer skips the other direction'
  inner, outer = to_screen(side * 4., 20., 0.)[0], [p[0] for row in glow.strips for *_, a, b in row for p in (a, b)]
  assert (min(outer) < inner - 40) if side < 0 else (max(outer) > inner + 40)
  alphas = [a for row in glow.strips[0] for a in row[1:3]]
  assert max(alphas) <= 255 and glow.strips[0][-1][1] == glow.strips[0][-1][2] == 0, 'fades out ahead'


def test_a_doubtful_edge_fades_and_nothing_is_drawn_without_one():
  sides = ground.Sides()
  sure = NS(roadEdges=[edge(-4), edge(4)], roadEdgeStds=[.1, 5.])
  for _ in range(40):
    left, right = sides.update(sure)
  assert left > .99 and right == 0
  assert sides.update(NS(roadEdges=[], roadEdgeStds=[]))[0] > .8, 'one missing picture does not take it away'
  assert ground.ground(edge(4), 1, 0., -7., -8., to_screen, 0, 0) is None
  bad = edge(4)
  bad.y[3] = np.nan
  assert ground.ground(bad, 1, 1., -7., -8., to_screen, 0, 0) is None
  assert ground.confidence(-1) == ground.confidence(2.) == 0 and ground.confidence(.1) == 1
  assert ground.beam([0., 1.], [0., 0.], .8, -7., -8., to_screen, 0, 1.) is None


def test_stop_signs_need_two_pictures_and_move_past():
  signs = ground.StopSigns()
  assert signs.update(9.9, ((20., 4.),), 10., 0., 10.) == ()
  assert signs.update(9.9, ((20., 4.),), 10., 0., 10.1) == (), 'the same picture again'
  (d, y), = signs.update(10.4, ((15., 4.),), 10., 0., 10.5)
  assert abs(d - 14.) < .6 and abs(y - 4.) < .1
  (d, _), = signs.update(None, (), 10., 0., 11.)
  assert abs(d - 9.) < .8
  assert signs.update(None, (), 10., 0., 12.1) == (), 'passed'
  signs.update(20., ((20., 4.),), 0., 0., 20.1)
  signs.update(20.5, ((20., 4.),), 0., 0., 20.6)
  for t in np.arange(20.7, 25., .1):
    left = signs.update(None, (), 0., 0., t)
  assert left == (), 'not seen again'


def test_a_sign_is_placed_by_its_size_and_read_only_while_fresh(tmp_path, monkeypatch):
  import json
  from openpilot.selfdrive.ui.onroad import scene_objects as so
  inverse = np.array([[0., 0., 1.], [1 / 1141.5, 0., -672 / 1141.5], [0., 1 / 1141.5, -380 / 1141.5]])
  frame = NS(size=(1344, 760), inverse=inverse, focal_length=1141.5)
  d, y = so.place_sign((.6, .4, 40 / 1344, 40 / 760), frame)
  assert abs(d - .65 * 1141.5 / 40) < .01 and abs(y - d * (.6 * 1344 + 20 - 672) / 1141.5) < .01
  assert so.place_sign((.6, .4, 3 / 1344, 3 / 760), frame) is None and so.place_sign((.98, .4, .03, .05), frame) is None
  path = tmp_path / 'scene.json'
  path.write_text(json.dumps({'eof': 10**10, 'bootEof': 10**10, 'stopSigns': [[18., 3.], [99., 0.]]}))
  monkeypatch.setattr(so, 'camera_clock', lambda: 10.2)
  assert so.read_stop_signs(10.2, path) == (10., ((18., 3.),))
  monkeypatch.setattr(so, 'camera_clock', lambda: 12.)
  assert so.read_stop_signs(12., path) == (None, ())


def test_only_the_scene_detector_reports_signs():
  from openpilot.selfdrive.ui.onroad import scene_yolox as yolo
  grid, strides = yolo.output_grid(yolo.SCENE_INPUT)
  raw = np.zeros((1, len(grid), 85), np.float32)
  raw[0, 100, 4], raw[0, 100, 5 + 11], raw[0, 100, 2:4] = 1., .9, 1.
  assert yolo.decode(raw, grid, strides, .5, include_signals=True) == []
  assert [r['kind'] for r in yolo.decode(raw, grid, strides, .5, include_signals=True, names=yolo.SCENE_NAMES)] == ['stop sign']
