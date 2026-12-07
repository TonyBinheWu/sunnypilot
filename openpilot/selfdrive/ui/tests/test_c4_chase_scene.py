from types import SimpleNamespace

import cv2
import numpy as np
import pyray as rl

from openpilot.cereal import log
from opendbc.car import structs
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.layout_profile import device_layout
from openpilot.selfdrive.ui.onroad import reality_scene, scene_road_paint as paint
from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene, VehicleStamp


def scene():
  view = RealityScene(device_layout('c4'), compact_chase=True)
  view.vehicle_texture = SimpleNamespace(id=1)
  return view


RECT = rl.Rectangle(0, 0, 476, 240)


def rgb(color):
  return color.r << 16 | color.g << 8 | color.b


def test_rear_range_never_moves_the_c4_camera_and_objects_need_no_class():
  view = scene()
  radar = log.RadarState.new_message()
  radar.leadOne.status, radar.leadOne.dRel = True, 3.6
  view.cells = [(5.5, .5, 1.), (23.5, 4.5, 1.), (23.5, 4.5, 2.), (24.5, 4.5, 2.)]
  destinations = []
  for observation in ('person', 'motorcycle', None):
    for rear in ((), [(-26., -9.)], [(-5., 2.)]):
      faces = view.geometry(RECT, None, radar, car_ok=True, rear=rear,
                            objects=[(observation, 3.6+RADAR_TO_CAMERA, 0, None), (None, 18, -3, None)])
      stamp, = [i for i, f in enumerate(faces) if isinstance(f, VehicleStamp)]
      assert rgb(faces[stamp+1][1]) == 0xB0BECA  # The close, stopped lead is visible above ego.
      assert [rgb(f[1]) for f in faces if not isinstance(f, VehicleStamp)].count(0xB0BECA) == 3
      dest = faces[stamp].destination
      assert dest.width > RECT.width * .17
      destinations.append((dest.x, dest.y, dest.width, dest.height))
  assert len(set(destinations)) == 1


def model_scene():
  m = log.ModelDataV2.new_message()
  z = list(range(2, 65, 2))
  def line(side):
    return dict(x=z, y=[side]*len(z))
  m.laneLines = [line(x) for x in (-4., -1.75, 1.75, 4.)]
  m.laneLineProbs = [0., .95, .95, 0.]
  m.roadEdges = [line(-3.5), line(3.5)]
  m.roadEdgeStds = [.1, .1]
  m.position = line(0.)
  m.timestampEof = 1_000_000_000
  return m


def test_oem_double_yellow_and_white_dashes_follow_observed_lanes():
  view, model = scene(), model_scene()
  def colors(left, right):
    return [(vs, rgb(c)) for vs, c in view.geometry(RECT, model, None, lane_codes=(None, left, right, None))]
  double, single = colors(24, 10), colors(21, 11)
  solid_count = sum(c == paint.YELLOW for _, c in single)
  assert solid_count > 0 and sum(c == paint.YELLOW for _, c in double) == 2 * solid_count
  # Projected gaps remain empty between the separate white dash ribbons.
  def gaps(faces):
    bounds = sorted((min(p.y for p in vs), max(p.y for p in vs)) for vs, c in faces if c == paint.WHITE)
    return sum(a - previous > .05 for (_, previous), (a, _) in zip(bounds, bounds[1:]))
  assert gaps(double) > 2 and gaps(single) == 0
  assert all(c != paint.YELLOW for _, c in colors(0, 0))
  model.laneLineProbs = [0.]*4
  assert not any(c in (paint.YELLOW, paint.WHITE) for _, c in colors(24, 10))


def test_c4_draw_marks_rear_ranges_and_expires_oem_paint_without_waiting_for_new_model(monkeypatch):
  class Messages(dict):
    pass

  now = [10.]
  car = structs.CarState(canValid=True, laneLineInfoMonoTime=10_000_000_000, leftLaneLine=24, rightLaneLine=10,
                         displayRearRightDistance=20., displayRearRightLateral=4.)
  sm = Messages(carState=car, modelV2=model_scene())
  sm.valid, sm.recv_frame, sm.logMonoTime = dict.fromkeys(sm, True), dict.fromkeys(sm, 2), dict.fromkeys(sm, 10_000_000_000)
  state = SimpleNamespace(sm=sm, started_frame=1)
  view = scene()
  view.font, view.next_objects, view.next_style_check = object(), float('inf'), float('inf')
  view.objects = [('truck', 9., -2., None)]
  labels = []
  for fn in ('draw_rectangle_gradient_v', 'draw_texture_pro', 'draw_triangle_fan', 'draw_rectangle_rec'):
    monkeypatch.setattr(rl, fn, lambda *_: None)
  monkeypatch.setattr(rl, 'draw_text_ex', lambda font, text, *_: labels.append(text))
  monkeypatch.setattr(reality_scene.time, 'monotonic', lambda: now[0])
  monkeypatch.setattr(view, 'draw_map', lambda *_: None)
  view.draw(RECT, state)
  assert labels == ['Rear']
  assert any(rgb(f[1]) == paint.YELLOW for f in view.faces if not isinstance(f, VehicleStamp))
  dest = next(f.destination for f in view.faces if isinstance(f, VehicleStamp))
  labels.clear()
  car.displayRearRightDistance = 0.
  now[0] += .36
  view.draw(RECT, state)
  assert not labels and not any(rgb(f[1]) == paint.YELLOW for f in view.faces if not isinstance(f, VehicleStamp))
  assert next(f.destination.width for f in view.faces if isinstance(f, VehicleStamp)) == dest.width


def test_junction_map_arms_require_a_visible_opening_in_chase_view():
  view, model = scene(), model_scene()
  view.junction = [[(0., 23.), (side*16., 23.)] for side in (-1, 1)]
  def has_arms():
    return any(rgb(c) == 0x576B82 for _, c in view.geometry(RECT, model, None))
  assert not has_arms()
  for sign, edge in zip((-1, 1), model.roadEdges):
    edge.y = [sign * (6.5 if 18 <= z < 30 else 3.5) for z in edge.x]
  assert has_arms()
  model.roadEdgeStds = [.6, .1]
  assert not has_arms()


def test_calibrated_visible_paint_preserves_gaps_and_rejects_occlusion_and_stale_frames(monkeypatch, tmp_path):
  model = model_scene()
  projection = np.array([[320., 480., 0.], [180., 0., 480.], [1., 0., 0.]])
  canvas = np.full((360, 640, 3), 35, dtype=np.uint8)

  def stripe(x, near, far, bgr):
    vertices = [(z, side, 1.5) for z, side in ((near, x-.09), (far, x-.09), (far, x+.09), (near, x+.09))]
    pixels = projection @ np.array(vertices).T
    cv2.fillConvexPoly(canvas, np.rint(pixels[:2]/pixels[2]).astype(np.int32).T.copy(), bgr)

  stripe(-3.5, 6, 23, (25, 25, 200))
  stripe(-1.75, 6, 22, (30, 195, 210))
  stripe(1.75, 6, 10, (215, 215, 215))
  stripe(1.75, 14, 21, (215, 215, 215))
  frame = SimpleNamespace(name='road', image=canvas, calibration=(0., 0., 0., 1.5), size=(640, 360),
                          inverse=np.linalg.inv(projection), boot_eof=model.timestampEof)
  lines = paint.observed_paint(frame, model)
  assert {c for _, c, _ in lines} == {paint.WHITE, paint.YELLOW, paint.RED}
  white = [points for idx, c, points in lines if c == paint.WHITE and idx == 2]
  assert len(white) == 2 and max(z for z, _ in white[0]) < min(z for z, _ in white[1])-2
  assert not paint.observed_paint(frame, model, [(0., 0., 1., 1.)])
  monkeypatch.setattr(paint, 'PACKET', tmp_path/'marks.json')
  paint.publish_paint(frame, model, [])
  packet = paint.read_paint()
  monkeypatch.setattr(paint, 'camera_clock', lambda: 1.1)
  assert paint.current_paint(packet, model.timestampEof)
  assert not paint.current_paint(packet, model.timestampEof + 201_000_000)
  model.timestampEof += 200_000_000
  assert not paint.observed_paint(frame, model)
  monkeypatch.setattr(paint, 'camera_clock', lambda: 1.6)
  assert not paint.current_paint(packet, frame.boot_eof)
