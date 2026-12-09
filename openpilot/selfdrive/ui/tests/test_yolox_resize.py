import cv2
import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_yolox as yolo


def test_reused_gpu_input_replaces_the_previous_lens_and_all_padding():
  dst = np.full((384, 640, 3), 255, np.uint8)
  for shape in [(360, 640), (400, 640), (640, 360)]:
    image = np.random.default_rng(5).integers(256, size=(*shape, 3), dtype=np.uint8)
    expected, vp = yolo.padded_input(image, yolo.ROAD_INPUT)
    actual, view = yolo.padded_input(image, yolo.ROAD_INPUT, out=dst)
    assert actual is dst and view == vp
    np.testing.assert_array_equal(actual, expected)


@pytest.mark.parametrize("size,src_shape,viewport", [
  (yolo.INPUT, (760, 1344), (416, 235)),
  (yolo.ROAD_INPUT, (604, 964), (612, 384)),
  (yolo.QUALITY_INPUT, (760, 1344), (640, 361)),
  (yolo.INPUT, (416, 416), (416, 416)),
])
def test_letterbox_matches_reference_and_resizes_into_final_buffer(monkeypatch, size, src_shape, viewport):
  h, w = src_shape
  source = np.random.default_rng(3).integers(256, size=(h, w * 2, 3), dtype=np.uint8)[:, ::2]
  source.flags.writeable = False
  reference = cv2.resize(source, viewport, interpolation=cv2.INTER_LINEAR)
  resize = cv2.resize
  written = []

  def record(*args, dst, **kwargs):
    result = resize(*args, dst=dst, **kwargs)
    assert result is dst
    written.append(dst)
    return result

  monkeypatch.setattr(cv2, "resize", record)
  image, actual = yolo.padded_input(source, size)
  assert actual == viewport and len(written) == 1 and np.shares_memory(written[0], image)
  vw, vh = viewport
  assert np.array_equal(image[:vh, :vw], reference)
  assert np.all(image[vh:] == 114) and np.all(image[:vh, vw:] == 114)


@pytest.mark.parametrize("overhead,top,left,upper,cw,ch", [(False, 220, 144, 83, 352, 166), (True, 216, 121, 14, 397, 191)])
def test_detail_strip_matches_separate_resize(overhead, top, left, upper, cw, ch):
  source = np.random.default_rng(4).integers(256, size=(320, 640, 3), dtype=np.uint8)[:, ::-1]
  source.flags.writeable = False
  image, viewport = yolo.padded_input(source)
  reference = image.copy()
  reference[top:] = cv2.resize(source[upper:upper + ch, left:left + cw], (416, 416 - top), interpolation=cv2.INTER_LINEAR)
  transform = yolo.add_detail_strip(image, viewport, source, overhead=overhead)
  assert transform == pytest.approx((top, left * 416 / 640, upper * 208 / 320, cw / 640, ch * 208 / (320 * (416 - top))))
  assert np.array_equal(image, reference)


def test_strided_destination_and_non_uint8_source_keep_assignment_semantics():
  source = np.random.default_rng(5).uniform(0, 255, (320, 640, 3)).astype(np.float32)
  image, viewport = yolo.padded_input(source)
  assert np.array_equal(image[:208], cv2.resize(source, viewport).astype(np.uint8))
  # A horizontally strided destination cannot serve as an OpenCV output.
  backing = np.zeros((416, 832, 3), dtype=np.uint8)
  view = backing[:, ::2]
  yolo.add_detail_strip(view, viewport, source)
  assert np.array_equal(view[220:], cv2.resize(source[83:249, 144:496], (416, 196)).astype(np.uint8))
  assert not backing[:, 1::2].any()
