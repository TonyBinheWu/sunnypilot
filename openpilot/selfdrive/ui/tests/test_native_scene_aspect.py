import cv2
import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad.scene_objects import camera_boxes, detector_input, preview_size, project


@pytest.mark.parametrize('width,height,focal', [(1344, 760, 1141.5), (1928, 1208, 2648.0)])
@pytest.mark.parametrize('center', [0.1, 0.5, 0.9])
def test_native_camera_letterbox_restores_ground_contacts_across_frame(width, height, focal, center):
  original = np.zeros((height, width, 3), np.uint8)
  left, right = round((center - 0.04) * width), round((center + 0.04) * width)
  top, bottom = round(0.55 * height), round(0.74 * height)
  original[top:bottom, left:right] = (0, 255, 0)
  small = cv2.resize(original, preview_size(width, height))
  canvas, viewport = detector_input(small)
  assert canvas.shape == (320, 320, 3)
  yy, xx = np.where(canvas[:, :, 1] > 220)
  native_box = np.array([xx.min(), yy.min(), xx.max() + 1 - xx.min(), yy.max() + 1 - yy.min()]) / 320
  restored = camera_boxes(native_box, viewport)
  sensor_box = np.array([left / width, top / height, (right - left) / width, (bottom - top) / height])
  assert restored == pytest.approx(sensor_box, abs=0.008)
  intrinsics = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1.0]])
  inverse = np.linalg.inv(intrinsics @ np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0]]))
  expect = project(sensor_box, (width, height), inverse, 1.5)
  actual = project(restored, (width, height), inverse, 1.5)
  assert expect is not None and actual == pytest.approx(expect, abs=0.3)
  assert abs(actual[1]) < 0.1 if center == 0.5 else (actual[1] > 0) == (center > 0.5)


def test_square_detector_input_is_unchanged_and_padding_is_not_a_contact():
  frame = np.zeros((320, 320, 3), np.uint8)
  canvas, full = detector_input(frame)
  assert canvas is frame
  box = np.array([0.2, 0.1, 0.3, 0.4])
  assert camera_boxes(box, full) == pytest.approx(box)
  _, viewport = detector_input(np.zeros((360, 640, 3), np.uint8))
  clipped = camera_boxes(np.array([0.3, 0.74, 0.2, 0.09]), viewport)
  assert clipped[1] + clipped[3] > 1
  assert project(clipped, (1344, 760), np.eye(3), 1.5) is None
