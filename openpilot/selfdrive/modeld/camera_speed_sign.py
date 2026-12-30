"""Local road-camera red-ring speed sign candidates. No navigation, UI, or vehicle speed inputs."""
import time
from functools import lru_cache

import numpy as np

# Only upright, white, numeric km/h signs in the supported range.
LIMITS = tuple(range(20, 121, 10))


def normalized_digit(mask):
  import cv2
  x, y, w, h = cv2.boundingRect(mask)
  return cv2.resize(mask[y:y+h, x:x+w], (20, 32), interpolation=cv2.INTER_AREA) >= 128


@lru_cache(maxsize=1)
def templates():
  import cv2
  from pathlib import Path
  from PIL import Image, ImageDraw, ImageFont
  fonts = Path(__file__).resolve().parents[1] / 'assets' / 'fonts'
  faces = [ImageFont.truetype(str(fonts / f'Inter-{weight}.ttf'), size)
           for weight in ('Regular', 'Bold') for size in (29, 36)]
  result = []
  for digit in range(10):
    variants = []
    for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX):
      for thickness in (3, 5, 7):
        image = np.zeros((64, 64), np.uint8)
        cv2.putText(image, str(digit), (4, 53), font, 2., 255, thickness, cv2.LINE_AA)
        variants.append(normalized_digit(image))
    for face in faces:
      glyph = Image.new('L', (64, 64))
      ImageDraw.Draw(glyph).text((4, 0), str(digit), font=face, fill=255)
      variants.append(normalized_digit(np.asarray(glyph)))
    result.append(variants)
  return np.asarray(result)


def read_face(face):
  import cv2
  # Remove the rim before segmenting. Refuse letters, extra strokes and decimal marks.
  y, x = np.ogrid[:96, :96]
  interior = (x - 47.5)**2 + (y - 47.5)**2 < 34**2
  gray = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY)
  if np.mean((face.min(axis=2) > 135)[interior]) < .5:
    return None
  ink = ((gray < 108) & interior).astype(np.uint8) * 255
  _, _, stats, _ = cv2.connectedComponentsWithStats(ink)
  glyphs = sorted((int(x), int(y), int(w), int(h)) for x, y, w, h, area in stats[1:] if area >= 10)
  # Two adjacent zeros can touch at the midpoint on a small 100 sign.
  if len(glyphs) == 2 and glyphs[0][2] <= 13 and 32 <= glyphs[1][2] <= 45:
    x, y, w, h = glyphs.pop()
    mid = w // 2
    glyphs.extend([(x, y, mid, h), (x + mid, y, w - mid, h)])
  if len(glyphs) not in (2, 3) or abs(glyphs[0][0] + sum(glyphs[-1][::2]) - 96) > 8:
    return None
  digits = ''
  for x, y, w, h in glyphs:
    if not (19 <= h <= 50 and 5 <= w <= 29 and abs(y + h / 2 - 48) < 5):
      return None
    sample = normalized_digit(ink[y:y+h, x:x+w])
    if not sample.any():
      return None
    contours, hierarchy = cv2.findContours(sample.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    holes = sum(link[3] >= 0 and cv2.contourArea(c) > 12 for c, link in zip(contours, hierarchy[0], strict=True))
    scores = ((templates() & sample).sum(axis=(2, 3)) / (templates() | sample).sum(axis=(2, 3))).max(axis=1)
    # Distinguish 6, 8 and 9 by their enclosed regions as well as stroke similarity.
    scores[np.asarray([1, 0, 0, 0, 1, 0, 1, 0, 2, 1]) != holes] = 0.
    second, best = np.argsort(scores)[-2:]
    if scores[best] < .68 or scores[best] - scores[second] < .065:
      return None
    digits += str(best)
  return int(digits) if not digits.startswith('0') and int(digits) in LIMITS else None


def detect(image):
  import cv2
  hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
  red = cv2.inRange(hsv, (0, 95, 75), (10, 255, 255)) | cv2.inRange(hsv, (170, 95, 75), (179, 255, 255))
  contours, _ = cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
  if len(contours) > 1500:
    return None
  result = None
  for contour in contours:
    x, y, w, h = cv2.boundingRect(contour)
    if not (42 <= w <= 190 and .89 <= w / h <= 1.12 and .66 <= cv2.contourArea(contour) / (w * h) <= .85):
      continue
    if x < 2 or y < 2 or x + w >= image.shape[1] - 2 or y + h >= image.shape[0] - 2:
      continue
    rim = cv2.resize(red[y:y+h, x:x+w], (96, 96))
    yy, xx = np.ogrid[:96, :96]
    r2 = (xx - 47.5)**2 + (yy - 47.5)**2
    if np.mean(rim[(r2 > 41**2) & (r2 < 46**2)] > 127) < .78 or np.mean(rim[r2 < 33**2] > 127) > .03:
      continue
    limit = read_face(cv2.resize(image[y:y+h, x:x+w], (96, 96)))
    if limit is None or result is not None:  # ambiguous or multiple signs
      return None
    result = limit, x + w / 2, y + h / 2, w
  return result


def read_frame(frame):
  import cv2
  # Upper road region only. Preserve native pixels and handle padded NV12 rows.
  raw = np.frombuffer(frame.data, np.uint8)
  w, h, stride, offset = frame.width, frame.height, frame.stride, frame.uv_offset
  x0, x1, bottom = w // 10 * 2, w * 9 // 20 * 2, h * 3 // 10 * 2
  y = raw[:h*stride].reshape(h, stride)[:bottom, x0:x1]
  uv = raw[offset:offset+h//2*stride].reshape(h//2, stride//2, 2)[:bottom//2, x0//2:x1//2]
  return detect(cv2.cvtColorTwoPlane(y, uv, cv2.COLOR_YUV2BGR_NV12))


def run():
  from openpilot.selfdrive.modeld.signal_color_shadow import configure_worker_scheduling
  configure_worker_scheduling()
  import cv2
  from msgq.visionipc import VisionIpcClient, VisionStreamType
  from openpilot.cereal import messaging
  from openpilot.common.params import Params
  from openpilot.selfdrive.ui import camera_sign
  confirm = camera_sign.Confirm() if Params().get_bool('ShowCameraSpeedSign') else None
  cv2.setNumThreads(1)
  client = VisionIpcClient('camerad', VisionStreamType.VISION_STREAM_ROAD, True)
  pm = messaging.PubMaster(['cameraSpeedSign'])
  previous = 0
  while True:
    if not client.is_connected() and not client.connect(False):
      time.sleep(1.)
      continue
    frame = client.recv(timeout_ms=100)
    if frame is None:
      continue
    stamp, number = int(client.timestamp_eof), int(client.frame_id)
    if stamp <= previous or not 0 <= time.monotonic_ns() - stamp < 120_000_000:
      continue
    previous = stamp
    observation = read_frame(frame)
    msg = messaging.new_message('cameraSpeedSign')
    msg.valid = int(frame.frame_id) == number and 0 <= msg.logMonoTime - stamp < 180_000_000
    sign = msg.cameraSpeedSign
    sign.timestampEof, sign.frameId = stamp, number
    if msg.valid and observation:
      sign.limitKph, sign.x, sign.y, sign.diameter = observation
    pm.send('cameraSpeedSign', msg)
    if confirm and msg.valid:
      now = time.monotonic()
      if (kph := confirm.update(observation[0] if observation else None, now)) is not None:
        camera_sign.write(kph, now)
    time.sleep(.15)


def main():
  try:
    run()
  except Exception:
    from openpilot.common.swaglog import cloudlog
    cloudlog.exception('Front-camera sign reader unavailable')
    # Disable this optional sensor until restart. Never repeat the last frame.
    while True:
      time.sleep(1)
