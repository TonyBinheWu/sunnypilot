from pathlib import Path
import subprocess
import sys
from textwrap import dedent
import time
import types
from unittest.mock import Mock

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_objects, scene_yolox as yolo
from openpilot.selfdrive.ui.onroad.scene_objects import SceneCpuBudget


def test_display_packet_reads_do_not_start_detector_workers():
  # Test in a new interpreter since other tests intentionally load the workers.
  source = """
    from pathlib import Path
    import sys
    from tempfile import TemporaryDirectory
    import numpy
    before = set(sys.modules)
    from openpilot.selfdrive.ui.onroad import scene_objects as objects, scene_occupancy as occupancy
    with TemporaryDirectory() as directory:
      objects.PACKET = Path(directory) / 'objects.json'
      occupancy.PACKET = Path(directory) / 'occupancy.json'
      assert objects.read_scene(10, include_signals=True) == ((), (), (), ())
      assert occupancy.read_cells(10) == ()
    worker_modules = {'concurrent.futures.thread', 'cv2', 'onnxruntime', 'openpilot.selfdrive.ui.onroad.scene_flow'}
    assert not (worker_modules & (set(sys.modules) - before))
    lens = objects.Lens('road', None)
    assert lens.flow.__class__.__name__ == 'CrossingFlow'
  """
  subprocess.run([sys.executable, '-c', dedent(source)], cwd=Path(__file__).resolve().parents[4], check=True)


def test_c4_runs_small_yolox_and_c3x_keeps_efficientdet(monkeypatch):
  small, local = Mock(), Mock()
  monkeypatch.setattr(yolo, 'YoloDetector', small)
  monkeypatch.setattr(scene_objects, 'RoadDetector', local)
  assert scene_objects.create_detector(compact=True) is small.return_value
  small.assert_called_once_with(side=yolo.SCENE_INPUT, adapt_to_budget=True)
  local.assert_not_called()
  assert scene_objects.create_detector(compact=False) is local.return_value
  local.assert_called_once_with(threads=2)
  small.assert_called_once()


def test_c4_falls_back_to_efficientdet(monkeypatch):
  local = Mock()
  monkeypatch.setattr(yolo, 'YoloDetector', Mock(side_effect=RuntimeError('cannot load model')))
  monkeypatch.setattr(scene_objects, 'RoadDetector', local)
  assert scene_objects.create_detector(compact=True) is local.return_value
  local.assert_called_once_with(threads=1)


@pytest.mark.parametrize('duration', [.1, .25, .5])
def test_yolox_works_a_quarter_of_the_time(duration):
  budget = SceneCpuBudget(range(4))
  budget.completed('cpu', 5., 5. + duration)
  assert budget.resume_after == pytest.approx(5. + 4 * duration)


def looking_ahead(**changes):
  # A level camera 1.25 m above the road, 640 x 360, focal length 500
  inverse = np.array([[0., 0., 1.], [1/500, 0., -320/500], [0., 1/500, -180/500]])
  return types.SimpleNamespace(**{'name': 'road', 'size': (640, 360), 'inverse': inverse, 'calibration': (0., 0., 0., 1.25),
                                  'focal_length': 500., **changes})


def seen(kind, metres, width, height, right=0.):
  scale, foot = 500 / metres, 180 + 500 * 1.25 / metres
  return kind, ((320 + (right - width/2) * scale) / 640, (foot - height * scale) / 360, width * scale / 640, height * scale / 360)


@pytest.mark.parametrize('box,result', [
  (seen('car', 12, 1.8, 1.5), 'car'), (seen('car', 12, 4.6, 1.5), 'car'), (seen('bus', 15, 2.5, 3.2), 'bus'),
  (seen('person', 10, .5, 1.7), 'person'), (seen('motorcycle', 10, .7, 1.6), 'motorcycle'),
  (seen('car', 10, .8, 1.5), 'motorcycle'),       # a scooter from behind
  (seen('car', 10, .5, .3), None),                # a lamp
  (seen('person', 10, 3., 2.), None),
  (('car', (.4, .2, .1, .1)), None),              # a sign well above the road
  (('car', (.4, .4, .1, .11)), 'car'),            # on a climbing road
  (('car', (0., .4, .02, .4)), 'car'),            # cut off by the edge of the picture
  (('traffic light', (.5, .2, .02, .05)), 'traffic light'),
  (('traffic light', (.5, .6, .02, .05)), None),  # a reflector on a post
])
def test_size_and_place_have_to_fit_the_class(box, result):
  rows = yolo.believable([box], looking_ahead())
  assert [kind for kind, _ in rows] == ([] if result is None else [result])
  assert yolo.believable([box], looking_ahead(inverse=None)) == [box]


def test_half_hidden_car_is_no_scooter():
  hidden, other = seen('car', 10, .95, 1.5), seen('car', 9, 1.8, 1.5, right=1.3)
  assert [kind for kind, _ in yolo.believable([hidden, other], looking_ahead())] == ['car', 'car']


def test_outer_wide_view_is_not_measured():
  box = ('car', (.02, .3, .05, .05))
  assert yolo.believable([box], looking_ahead(name='wide', focal_length=300.)) == [box]


@pytest.mark.parametrize('kind,score,color,kept', [
  ('car', .6, 'unknown', True), ('car', .5, 'unknown', False), ('motorcycle', .6, 'unknown', True),
  ('traffic light', .6, 'red', True), ('traffic light', .5, 'red', False), ('traffic light', .7, 'unknown', False), ('traffic light', .8, 'unknown', True)])
def test_scene_needs_more_certainty_for_dark_signals(monkeypatch, kind, score, color, kept):
  from openpilot.selfdrive.ui.onroad import scene_signals
  monkeypatch.setattr(scene_signals, 'lamp_sample', lambda *_, **__: (color, .5))
  detector = yolo.YoloDetector.__new__(yolo.YoloDetector)
  detector.side, detector.threshold, detector.confirmed = yolo.SCENE_INPUT, yolo.SCENE_THRESHOLD, {}
  detector.infer = lambda image, threshold: [{'kind': kind, 'score': score, 'box': [100., 60., 160., 120.]}]
  frame = types.SimpleNamespace(name='road', image=np.zeros((362, 640, 3), np.uint8), size=(1344, 760), boot_eof=10**9)
  assert bool(detector.detect_frame(frame)) is kept


def test_c3x_yields_when_cpu_pool_is_busy_and_returns_on_fresh_headroom():
  budget = SceneCpuBudget(range(4), compact=False)
  busy = [100, 97, 94, 88, 0, 0, 0, 0]
  ready = [80, 65, 90, 85, 100, 100, 100, 100]
  assert not budget.available(busy, 2., 2.1)
  assert budget.available(ready, 2.5, 2.51)
  budget.completed('cpu', 2.51, 2.85)
  assert budget.available(ready, 2.5, 2.85)
  assert not budget.available(ready, 2.5, 4.1)


def test_scene_budget_yields_before_a_second_slow_cpu_exposure():
  budget = SceneCpuBudget(range(4))
  available = [76, 74, 62, 70, 57, 92, 98, 50]
  rising = [91, 90, 87, 89, 60, 93, 98, 47]
  assert budget.available(available, 15.74, 15.89)
  budget.completed('efficientdet-cpu', 15.89, 16.72)
  assert not budget.available(rising, 16.30, 16.72)
  assert not budget.available(available, 17.50, 17.52)
  assert budget.available(available, 18.61, 18.73)


@pytest.mark.parametrize('backend', ['cpu', 'efficientdet-cpu'])
def test_scene_budget_accounts_for_backend_and_rejects_stale_samples(backend):
  budget = SceneCpuBudget(range(4))
  usage = [70] * 4
  budget.completed(backend, 3., 3.8)
  assert not budget.available(usage, 3.7, 3.81)
  assert not budget.available(usage, 3.7, 6.)
  assert budget.available(usage, 6., 6.01)


def test_scene_model_is_the_verified_taiwan_one():
  assert yolo.model_spec(yolo.SCENE_INPUT) == (yolo.SCENE_MODEL, yolo.SCENE_SHA256)
  assert yolo.model_spec(yolo.ROAD_INPUT)[0] == yolo.MODEL
  assert len(yolo.verified_model(yolo.SCENE_INPUT)) > 3_000_000


def test_yolox_preserves_unclipped_camera_boxes_and_letterbox_colour_order():
  src = np.full((100, 200, 3), (10, 50, 160), np.uint8)
  img, viewport = yolo.padded_input(src)
  assert viewport == (416, 208) and tuple(img[0, 0]) == (10, 50, 160) and tuple(img[-1, 0]) == (114, 114, 114)
  pad = {"kind": "truck", "box": [1, 209, 20, 245]}
  clipped = {"kind": "car", "box": [-20, 16, 80, 167]}
  exact = {"kind": "person", "box": [104, 52, 208, 156]}
  out = yolo.source_boxes([pad, clipped, exact], viewport)
  assert [k for k, _ in out] == ["car", "person"]
  assert out[0][1][0] < 0 and out[1][1] == pytest.approx((.25, .25, .25, .5))


def test_rectangular_nano_keeps_the_full_view_and_matches_onnx_output():
  img, viewport = yolo.padded_input(np.full((480, 640, 3), 10, np.uint8), yolo.ROAD_INPUT)
  assert img.shape == (384, 640, 3) and viewport == (512, 384)
  assert img[383, 511, 0] == 10 and img[383, 512, 0] == 114
  detector = yolo.YoloDetector(side=yolo.ROAD_INPUT)
  assert detector.grid.shape == (5040, 2)
  np.testing.assert_array_equal(detector.grid[[79, 80, 3839]], [[79, 0], [0, 1], [79, 47]])
  assert detector.infer(img) == []


def test_rectangular_nano_steps_down_after_repeated_overruns(monkeypatch):
  detector = yolo.YoloDetector(side=yolo.ROAD_INPUT, adapt_to_budget=True)
  options = detector.session.get_session_options()
  assert not options.enable_cpu_mem_arena and not options.enable_mem_pattern
  frame = types.SimpleNamespace(image=np.zeros((360, 640, 3), np.uint8), name='road', size=(640, 360), boot_eof=10**9)
  ticks = iter((0, .12, 1, 1.03, 2, 2.12, 3, 3.12, 4, 4.12))
  monkeypatch.setattr(time, 'monotonic', lambda: next(ticks))
  for _ in range(5):
    assert detector.side == yolo.ROAD_INPUT
    assert detector.detect_frame(frame) == []
  assert detector.side == 416 and len(detector.grid) == 3549
  assert detector.detect(np.zeros((360, 640, 3), np.uint8)) == []


@pytest.mark.parametrize('lens', ['road', 'wide'])
def test_nano_detail_strip_uses_one_inference_and_original_camera_coordinates(lens):
  detector = yolo.YoloDetector.__new__(yolo.YoloDetector)
  detector.side, detector.threshold, detector.confirmed = yolo.INPUT, .25, {}
  source = np.full((480, 640, 3), 100, np.uint8)
  frame = types.SimpleNamespace(image=source, name=lens, size=(1280, 960), boot_eof=10**9)
  # 416 x 312 full view, 12 px gutter, 416 x 92 detail view of a 352 x 78 crop.
  x, y = 144 + 80*352/416, 211 + 20*78/92
  w, h = 40*352/416, 60*78/92
  full_box = [x*.65, y*.65, (x+w)*.65, (y+h)*.65]
  detector.infer = Mock(return_value=[
    {'kind': 'motorcycle', 'score': .8, 'box': [80, 344, 120, 404]},
    {'kind': 'car', 'score': .5, 'box': full_box},
    {'kind': 'person', 'score': .45, 'box': full_box},
    {'kind': 'motorcycle', 'score': .9, 'box': [80, 310, 120, 370]},  # seam
    {'kind': 'bicycle', 'score': .9, 'box': [0, 344, 120, 404]},  # crop edge
  ])
  result = detector.detect_frame(frame)
  detector.infer.assert_called_once()
  assert [kind for kind, _ in result] == ['motorcycle', 'person']
  assert result[0][1] == pytest.approx((x/640, y/480, w/640, h/480))


def test_sparse_candidates_match_dense_cpu_decoder():
  raw = np.zeros((1, 3549, 85), np.float32)
  for k, obj, label in ((20, .9, 3), (30, .8, 2), (40, .45, 0), (80, .5, 9), (100, .7, 10)):
    raw[0, k, 4], raw[0, k, label+5] = obj, 1.
  cls = raw[0,:,5:]
  grid, strides = yolo.output_grid()
  cpu = yolo.decode(raw, grid, strides, .35, include_signals=True)
  compact = yolo.decode_candidates(raw[0,:,:4], cls.max(axis=1)*raw[0,:,4], cls.argmax(axis=1).astype(np.float32), grid, strides, .35)
  assert compact == cpu and [d['kind'] for d in cpu] == ['motorcycle', 'car', 'traffic light', 'person']


def test_cross_class_nms_retains_overlapping_neighbours_and_pedestrians():
  grid, strides = yolo.output_grid()
  raw = np.zeros((1, len(grid), 85), np.float32)
  # First three outlines identical; 4th overlaps half its width with the car.
  for i, (kind, center, score) in enumerate(((2, 15, .92), (7, 15, .89), (0, 15, .85), (5, 19, .8))):
    raw[0, i, :4] = [center-i, 30, np.log(9), np.log(10)]
    raw[0, i, 4], raw[0, i, 5+kind] = score, 1.
  assert [o['kind'] for o in yolo.decode(raw, grid, strides)] == ['car', 'person', 'bus']


def test_onnx_cpu_session_loads_shipped_weights_and_empty_input():
  pytest.importorskip('onnxruntime')
  assert yolo.YoloDetector().detect(np.zeros((240, 536, 3), dtype=np.uint8)) == []


def test_weak_box_needs_same_lens_position_and_recent_strong_detection():
  detector = yolo.YoloDetector.__new__(yolo.YoloDetector)
  detector.side, detector.threshold, detector.confirmed = yolo.INPUT, .25, {}
  image = np.zeros((20, 40, 3), np.uint8)

  def run(ms, score, lens='road', x=8):
    frame = types.SimpleNamespace(name=lens, image=image, size=(40, 20), boot_eof=ms * 1_000_000)
    detector.infer = Mock(return_value=[] if score is None else [
      {'kind': 'car', 'box': [x, 10, x+40, 40], 'score': score}])
    return detector.detect_frame(frame)

  assert run(1000, .8)
  assert not run(1010, .2, 'wide')
  assert run(1250, .19) and run(1500, .16)
  assert not run(1700, .2)
  assert run(1900, .8)
  assert not run(2000, .2, x=100)
  assert run(2200, .8)
  assert not run(2300, None)
  assert not run(2400, .23)
  assert run(2500, .8)
  assert not run(2450, .24)


def test_compact_nano_accepts_upper_strip_lamps_and_people_only_inside_crop():
  src = np.zeros((360, 640, 3), np.uint8)
  image, viewport = yolo.padded_input(src)
  transform = yolo.add_detail_strip(image, viewport, src, overhead=True)
  top, ox, oy, sx, sy = transform
  def box(kind, x, y):
    return dict(kind=kind, score=.6, box=[x, y, x+8, y+6])
  full = box('traffic light', 0, 0)
  full['box'] = [ox+40*sx, oy+20*sy, ox+48*sx, oy+26*sy]
  mapped = yolo.merge_detail_strip([full, box('traffic light', 40, top+20),
                                    box('person', 66, top+40), box('traffic light', 70, top-2)],
                                   viewport, transform, overhead=True)
  assert [det['kind'] for det in mapped] == ['traffic light', 'person']
  assert mapped[0]['box'] == full['box']


class Cores:
  """A picture takes a time by core. Follows where the work was put."""
  def __init__(self, small=.35, fast=.1, used=60):
    from openpilot.selfdrive.ui.onroad.scene_objects import InferencePlace
    self.now, self.seconds, self.used, self.at, self.runs = 100., {True: fast, False: small}, used, {0, 1, 2, 3}, []
    self.place = InferencePlace({0, 1, 2, 3}, clock=lambda: self.now, move=self.move)

  def move(self, cores):
    self.at = cores

  def pictures(self, count):
    for _ in range(count):
      self.place.choose([70, 70, 70, 70, self.used, 60, 90, 40], self.now, self.now)
      with self.place.inference():
        fast = self.at == {4}
        self.runs.append(fast)
        self.now += self.seconds[fast]
      assert self.at == {0, 1, 2, 3}
      self.now += 1.
    return self.runs[-count:]


def test_inference_uses_the_fast_core_after_timing_the_small_ones():
  cores = Cores()
  assert cores.pictures(6) == [False, False, True, True, True, True]
  cores.used = 95
  assert not any(cores.pictures(3))
  cores.used = 60
  assert all(cores.pictures(3))


def test_inference_leaves_a_fast_core_that_is_not_faster():
  runs = Cores(fast=.34).pictures(200)
  assert 2 <= sum(runs) <= 6  # one try a minute


def test_inference_returns_to_the_small_cores_after_an_error_or_without_the_fast_one():
  cores = Cores()
  cores.pictures(3)
  with pytest.raises(ValueError), cores.place.inference():
    raise ValueError
  assert cores.at == {0, 1, 2, 3}

  def off(wanted):
    if wanted == {4}:
      raise OSError
    cores.at = wanted
  cores.place.move = off
  assert cores.pictures(2) == [False, False]
  cores.place.choose([70] * 8, cores.now - 2., cores.now)
  assert not cores.place.fast  # the load is not known
