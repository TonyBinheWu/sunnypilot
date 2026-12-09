import sys
import time
import types
from unittest.mock import Mock

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_chestnut as usb, scene_yolox as yolo
from openpilot.selfdrive.ui.onroad.scene_objects import SceneCpuBudget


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
  budget.completed('cpu', 15.89, 16.72)
  assert not budget.available(rising, 16.30, 16.72)
  assert not budget.available(available, 17.50, 17.52)
  assert budget.available(available, 18.61, 18.73)


@pytest.mark.parametrize('backend', ['cpu', 'efficientdet-cpu', 'chestnut-shared'])
def test_scene_budget_accounts_for_backend_and_rejects_stale_samples(backend):
  budget = SceneCpuBudget(range(4))
  usage = [70] * 4
  budget.completed(backend, 3., 3.8)
  assert budget.available(usage, 3.7, 3.81) == (backend == 'chestnut-shared')
  assert not budget.available(usage, 3.7, 6.)
  assert budget.available(usage, 6., 6.01)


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


def test_compact_gpu_decoder_and_dense_cpu_decoder_agree():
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


def test_no_usb_probe_when_driving_reserves_the_card(monkeypatch):
  from openpilot import common
  get = Mock(side_effect=AssertionError("secondary user opened the driving GPU"))
  monkeypatch.setattr(common, 'sunny_models', types.SimpleNamespace(internal_primary=lambda boot: False), raising=False)
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', types.SimpleNamespace(get_usbgpu_device=get, is_current_usbgpu_firmware=lambda product: True))
  assert not usb.bridge_available()
  get.assert_not_called()


@pytest.mark.parametrize("reply, backend", [([], 'chestnut'), ('late', 'cpu'), ('wrong', 'cpu'), ('disconnected', 'cpu')])
def test_no_stale_gpu_result_is_reused_or_confused_with_empty_detections(reply, backend):
  cpu = Mock(threshold=.5)
  cpu.detect.return_value = [('person', (.1, .1, .2, .2))]
  d = usb.AutoDetector(cpu)
  d.next_probe, d.ready = float('inf'), True
  d.budget = .1
  d.shared = np.empty(usb.SHAPE, dtype=np.uint8)
  process, channel = Mock(pid=123), Mock()
  d.process, d.channel = process, channel
  process.is_alive.return_value = reply != 'disconnected'
  channel.poll.return_value = reply != 'late'
  channel.recv.return_value = (0 if reply == 'wrong' else 1, reply)
  out = d.detect(np.zeros((200, 300, 3), dtype=np.uint8))
  assert d.last_backend == backend
  if backend == 'cpu':
    assert out[0][0] == 'person'
    cpu.detect.assert_called_once()
    assert d.channel is None and d.next_probe > 0
  else:
    assert out == []
    cpu.detect.assert_not_called()


def test_onnx_cpu_session_loads_shipped_weights_and_empty_input():
  pytest.importorskip('onnxruntime')
  assert yolo.YoloDetector().detect(np.zeros((240, 536, 3), dtype=np.uint8)) == []


def test_bridge_warmup_admits_slower_cards_with_margin_and_hard_ceiling():
  assert usb.warm_budget([.088, .09, .091, .10, .093]) == pytest.approx(.093*1.25+.012)
  assert usb.warm_budget([.149, .143, .158, .155, .15]) == usb.MAX_WAIT
  assert usb.warm_budget([.15, .19, .2, .22, .27]) is None
  assert usb.warm_budget([.03]*4+[float('nan')]) is None
  assert usb.warm_budget([]) is None


def test_nearly_expired_camera_frame_uses_local_path_without_disturbing_ready_card(monkeypatch):
  d = usb.AutoDetector(Mock())
  d.next_probe, d.ready, d.budget = float('inf'), True, .14
  d.process, d.channel = Mock(), Mock()
  monkeypatch.setattr(usb.time, 'monotonic', lambda: 100.)
  frame = types.SimpleNamespace(stamp=99.48, image=np.zeros((20, 40, 3), np.uint8))
  d.detect_frame(frame)
  d.channel.send.assert_not_called()
  d.cpu.detect_frame.assert_called_once_with(frame)
  assert d.last_backend == 'cpu' and d.ready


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


def test_chestnut_temporal_confirmation_is_local_to_lens_and_backend(monkeypatch):
  cpu = yolo.YoloDetector.__new__(yolo.YoloDetector)
  cpu.side, cpu.threshold, cpu.confirmed = yolo.INPUT, .25, {}
  auto = usb.AutoDetector(cpu)
  auto.ready, auto.budget, auto.next_probe = True, .1, float('inf')
  auto.process, auto.channel = Mock(), Mock()
  auto.shared = np.empty(usb.SHAPE, np.uint8)
  monkeypatch.setattr(usb.time, 'monotonic', lambda: 10.)
  image = np.zeros((40, 80, 3), np.uint8)
  def run(lens, ms, score):
    frame = types.SimpleNamespace(name=lens, stamp=10., size=(80, 40), image=image, boot_eof=ms * 1_000_000)
    boxes = [{'kind': 'car', 'score': score, 'box': [40, 40, 100, 100]}]
    auto.channel.recv.return_value = (auto.sequence + 1, boxes)
    return auto.detect_frame(frame)
  assert run('road', 1000, .8)
  assert not run('wide', 1010, .2)
  assert run('road', 1200, .2)
  assert not run('road', 1800, .2)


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
