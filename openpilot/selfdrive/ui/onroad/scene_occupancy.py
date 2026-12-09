"""Optional native display of fresh elevated surfaces from the existing ROAD occupancy network."""
import json
import logging
from pathlib import Path
from threading import Lock
import time

import numpy as np

PACKET = Path('/dev/shm/driving-scene-occupancy.json')
MAX_AGE = .9
CELL_LIMIT = 96
HALF_X, HALF_Y = .34, .34 * 126/224
logger = logging.getLogger(__name__)


def camera_clock():
  # camerad timestamps use CLOCK_BOOTTIME (includes time suspended on AGNOS).
  if hasattr(time, 'CLOCK_BOOTTIME'):
    return time.clock_gettime(time.CLOCK_BOOTTIME)
  return time.monotonic()


def read_cells(now):
  try:
    with PACKET.open('rb') as f:
      packet = json.loads(f.read(12288))
    if not (0 <= now-packet['stamp'] < MAX_AGE and 0 <= camera_clock()-packet['bootEof']*1e-9 < MAX_AGE):
      return ()
    return tuple((x, y, z) for x, y, z in packet['cells'][:CELL_LIMIT]
                 if 2 <= x <= 45.5 and abs(y) <= 17.5 and 1 <= z <= 6)
  except (OSError, KeyError, TypeError, ValueError):
    return ()


def optical_crop(width, height, focal):
  # Chroma-aligned crop corresponding to the optical field on which the network was trained.
  half_w, half_h = focal * HALF_X, focal * HALF_Y
  roi = tuple(round(n/2)*2 for n in (width/2-half_w, height/2-half_h, width/2+half_w, height/2+half_h))
  x0, y0, x1, y1 = roi
  return roi if 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height else None


def elevated_cells(occupied, visible_free, inverse, height, roi):
  if occupied.shape != (1, 43, 36, 64) or visible_free.shape != occupied.shape:
    raise ValueError('Unexpected occupancy output dimensions')
  grid = occupied[0]
  peak = grid.argmax(axis=0)
  confidence = np.take_along_axis(grid, peak[None], axis=0)[0]
  valid = (confidence >= .22) & (confidence <= 1) & np.isfinite(visible_free[0,0])
  row, col = np.nonzero(valid)
  depth = peak[row, col] + 2.5
  x0, y0, x1, y1 = roi
  pixels = np.array([x0+(col+.5)*(x1-x0)/64, y0+(row+.5)*(y1-y0)/36, np.ones_like(depth)])
  forward, right, down = (inverse @ pixels) * depth
  up = height - down
  valid = (forward >= 2) & (forward <= 45) & (np.abs(right) <= 17) & (up >= .5) & (up <= 6)
  cells = np.column_stack([np.floor(forward[valid])+.5, np.floor(right[valid])+.5, np.floor(up[valid]+.5)])
  # Multiple pixels seeing the same 1 m cell contribute one display primitive.
  return np.unique(cells, axis=0)[:CELL_LIMIT].tolist()


class SceneOccupancy:
  def __init__(self):
    self.pool = self.job = self.session = None
    self.next_settings = self.next_frame = 0.
    self.enabled = False
    self.generation = 0
    self.last_calibration = None
    self.published = False
    self.lock = Lock()

  def invalidate(self):
    with self.lock:
      if self.last_calibration is not None:
        self.generation += 1
        self.last_calibration = None
      if self.published:
        PACKET.unlink(missing_ok=True)
        self.published = False

  def poll(self, now):
    if now >= self.next_settings:
      from openpilot.selfdrive.carrot.server.services.web_settings import read_web_settings
      self.next_settings = now + 1.
      self.enabled = read_web_settings().get('vision_environment_occupancy') is True
      if not self.enabled:
        self.invalidate()
    if self.job is None:
      if not self.enabled:
        self.session = None
      return
    if not self.job.done():
      return
    done, self.job = self.job, None
    try:
      if not done.result():
        # Keep classification responsive when the device cannot meet the exposure-to-display deadline.
        self.next_frame = now + 2.
    except Exception as exc:
      logger.warning('Native display occupancy unavailable: %s', exc)
      self.next_frame = now + 30.

  def offer(self, buf, stamp, boot_eof, inverse, height, focal, resize):
    if not self.enabled:
      return
    calibration = np.append(inverse.ravel(), height)
    if self.last_calibration is not None and not np.allclose(self.last_calibration, calibration, atol=.002, rtol=.004):
      self.invalidate()
    self.last_calibration = calibration
    if self.job is not None or stamp < self.next_frame:
      return
    roi = optical_crop(buf.width, buf.height, focal)
    if roi is None:
      return
    bgr = resize(buf, 224, 126, roi)
    if self.pool is None:
      from concurrent.futures import ThreadPoolExecutor
      self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='scene-occupancy')
    self.next_frame = stamp + .45
    self.job = self.pool.submit(self.infer, bgr, inverse, height, roi, stamp, boot_eof, self.generation)

  def infer(self, bgr, inverse, height, roi, stamp, boot_eof, generation):
    if self.session is None:
      from urllib.request import Request, urlopen
      import onnxruntime as ort
      from openpilot.common.front_occupancy_model import MODEL, verify_model
      if not verify_model(MODEL):
        # Use the same opt-in, pinned, atomic installation as the web viewer.
        with urlopen(Request('http://127.0.0.1:7000/api/vision/occupancy/model', method='HEAD'), timeout=75):
          pass
        if not verify_model(MODEL):
          raise ValueError('Occupancy model integrity')
      options = ort.SessionOptions()
      options.intra_op_num_threads = 2
      options.inter_op_num_threads = 1
      options.add_session_config_entry('session.intra_op.allow_spinning', '0')
      self.session = ort.InferenceSession(str(MODEL), sess_options=options, providers=['CPUExecutionProvider'])
    if not 0 <= camera_clock()-boot_eof*1e-9 < MAX_AGE:
      return False
    rgb = bgr[:, :, ::-1].astype(np.float32) / 255.
    rgb -= np.array([.485, .456, .406], dtype=np.float32)
    rgb /= np.array([.229, .224, .225], dtype=np.float32)
    batch = np.ascontiguousarray(rgb.transpose(2,0,1)[None])
    occupied, visible_free = self.session.run(['occupied', 'visible_free'], {'rgb': batch})
    cells = elevated_cells(occupied, visible_free, inverse, height, roi)
    # The detector may be processing another lens. Publish at inference completion.
    with self.lock:
      if (self.enabled and generation == self.generation and 0 <= camera_clock()-boot_eof*1e-9 < MAX_AGE
          and 0 <= time.monotonic()-stamp < MAX_AGE):
        tmp = PACKET.with_suffix('.tmp')
        tmp.write_text(json.dumps({'stamp': stamp, 'bootEof': boot_eof, 'cells': cells}))
        tmp.replace(PACKET)
        self.published = True
        return True
    return False
