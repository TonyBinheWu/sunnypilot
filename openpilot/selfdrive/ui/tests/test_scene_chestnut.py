import sys
import types
from unittest.mock import Mock

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_chestnut as usb, scene_yolox as yolo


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


def test_compact_gpu_decoder_and_dense_cpu_decoder_agree():
  raw = np.zeros((1, 3549, 85), np.float32)
  for k, obj, label in ((20, .9, 3), (30, .8, 2), (40, .45, 0), (80, .5, 9)):
    raw[0, k, 4], raw[0, k, label+5] = obj, 1.
  cls = raw[0,:,5:]
  grid, strides = yolo.output_grid()
  cpu = yolo.decode(raw, grid, strides, .35)
  compact = yolo.decode_candidates(raw[0,:,:4], cls.max(axis=1)*raw[0,:,4], cls.argmax(axis=1).astype(np.float32), grid, strides, .35)
  assert compact == cpu and [d['kind'] for d in cpu] == ['motorcycle', 'car', 'person']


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
  d.cpu.detect.assert_called_once()
  assert d.last_backend == 'cpu' and d.ready
