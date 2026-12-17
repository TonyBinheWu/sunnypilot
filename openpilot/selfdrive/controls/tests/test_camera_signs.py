"""Synthetic front camera fixtures. These do not measure real-world sign recognition accuracy."""
from types import SimpleNamespace as NS

import cv2
import numpy as np
import pytest

from openpilot.selfdrive.modeld.camera_speed_sign import LIMITS, detect, read_frame


def sign_image(label, rim=(0, 0, 240)):
  frame = np.full((160, 260, 3), 45, np.uint8)
  cv2.circle(frame, (100, 80), 48, rim, -1)
  cv2.circle(frame, (100, 80), 38, (255, 255, 255), -1)
  scale = 1.25 if len(str(label)) == 2 else .97
  font = cv2.FONT_HERSHEY_SIMPLEX
  (w, h), _ = cv2.getTextSize(str(label), font, scale, 3)
  cv2.putText(frame, str(label), (100 - w//2, 80 + h//2), font, scale, (0, 0, 0), 3, cv2.LINE_AA)
  return frame


@pytest.mark.parametrize('limit', LIMITS)
def test_numeric_signs(limit):
  assert detect(sign_image(limit))[0] == limit


@pytest.mark.parametrize('label', ['35', '00', '10', '130', 'X', 'P', ''])
def test_other_labels(label):
  assert detect(sign_image(label)) is None


def test_ambiguous_or_wrong_rim():
  assert detect(np.hstack((sign_image(60), sign_image(90)))) is None
  assert detect(sign_image(80, (240, 0, 0))) is None


def test_camera_padded_nv12():
  frame = np.zeros((400, 640, 3), np.uint8)
  frame[30:190, 160:420] = sign_image(50)
  yuv = cv2.cvtColor(frame, cv2.COLOR_BGR2YUV_I420).reshape(-1)
  data = np.zeros((604, 672), np.uint8)
  data[:400, :640] = yuv[:256000].reshape(400, 640)
  data[404:, :640:2] = yuv[256000:320000].reshape(200, 320)
  data[404:, 1:640:2] = yuv[320000:].reshape(200, 320)
  camera = NS(data=data, width=640, height=400, stride=672, uv_offset=404*672)
  assert read_frame(camera)[0] == 50


@pytest.mark.parametrize('value', [30, 50, 60, 80, 100, 120])
def test_unseen_font_approach(value):
  from pathlib import Path
  from PIL import Image, ImageDraw, ImageFont
  face = Path(__file__).resolve().parents[2] / 'assets/fonts/Inter-SemiBold.ttf'
  font = ImageFont.truetype(str(face), 29 if value >= 100 else 36)
  image = Image.new('RGB', (260, 160), (45, 45, 45))
  draw = ImageDraw.Draw(image)
  draw.ellipse((52, 32, 148, 128), fill='white', outline='red', width=10)
  x, y, u, v = draw.textbbox((0, 0), str(value), font=font)
  draw.text((100 - (x+u)/2, 80 - (y+v)/2), str(value), font=font, fill='black')
  for size in (64, 80, 96, 120):
    frame = cv2.resize(np.asarray(image)[:, :, ::-1], None, fx=size/96, fy=size/96)
    assert detect(frame)[0] == value
