"""Optional native display of fresh elevated surfaces from the existing ROAD occupancy network."""
import json
import logging
import os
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


def read_surface(now):
  from openpilot.selfdrive.ui.onroad.scene_depth import BAND_LIMIT, POINT_LIMIT, Surface
  try:
    with PACKET.open('rb') as f:
      packet = json.loads(f.read(16384))
    stamp, eof, frame = packet['stamp'], packet['bootEof'], packet.get('frame', -1)
    if type(frame) is not int or type(eof) is not int:
      return Surface()
    ages = (now-stamp, camera_clock()-eof*1e-9)
    if not all(0 <= age < MAX_AGE for age in ages):
      return Surface()

    def inside(x, y, z):
      return 2 <= x <= 45 and abs(y) <= 17 and -.65 <= z <= 6

    cells = tuple((x, y, z) for x, y, z in packet['cells'][:CELL_LIMIT]
                  if 2 <= x <= 45.5 and abs(y) <= 17.5 and 1 <= z <= 6)
    points = tuple(tuple(p) for p in packet.get('points', [])[:POINT_LIMIT] if inside(*p))
    bands = tuple(tuple(b) for b in packet.get('bands', [])[:BAND_LIMIT] if inside(*b[:3]) and inside(*b[3:]) and 0 < b[3]-b[0] <= 9)
    motion = packet.get('motion')
    if motion is not None:
      speed, yaw = motion
      if not (0 <= speed <= 80 and abs(yaw) <= 2):
        return Surface()
      motion = speed, yaw
    return Surface(frame, eof, cells, points, bands, now+MAX_AGE-max(ages), motion, stamp)
  except (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError):
    return Surface()


def read_cells(now):
  return read_surface(now).cells


def optical_crop(width, height, focal):
  # Chroma-aligned crop corresponding to the optical field on which the network was trained.
  half_w, half_h = focal * HALF_X, focal * HALF_Y
  roi = tuple(round(n/2)*2 for n in (width/2-half_w, height/2-half_h, width/2+half_w, height/2+half_h))
  x0, y0, x1, y1 = roi
  return roi if 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height else None


def elevated_cells(occupied, visible_free, inverse, height, roi):
  from openpilot.selfdrive.ui.onroad.scene_depth import reconstruct
  return reconstruct(occupied, visible_free, inverse, height, roi)[0]


def idle_depth_worker(cores):
  # This runs only in the optional worker, before ORT creates its CPU pool.
  # Never expand the manager's mask or change the detector / driving threads.
  os.sched_setscheduler(0, os.SCHED_IDLE, os.sched_param(0))
  os.sched_setaffinity(0, cores)
  if os.sched_getscheduler(0) != os.SCHED_IDLE or not os.sched_getaffinity(0) <= cores:
    raise RuntimeError('Idle depth worker scheduling unavailable')


class SceneOccupancy:
  def __init__(self, *, idle_cores=()):
    # On C4 both USB controllers and UFS deliver interrupts to CPU0.
    # Leave that CPU out of the optional pool whenever there is a choice.
    allowed = frozenset(idle_cores) & {0, 1, 2, 3, 4}
    self.idle_cores = (allowed - {0}) or allowed
    self.pool = self.job = self.session = None
    self.next_settings = self.next_frame = 0.
    self.enabled = False
    self.generation = 0
    self.last_calibration = None
    self.published = False
    self.yield_until = 0.
    self.between_detections = False
    self.admitted = True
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

  def offer(self, buf, stamp, boot_eof, inverse, height, focal, resize, *, frame_id, motion):
    if not self.enabled or not self.admitted:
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
    if frame_id != buf.frame_id:
      return
    bgr = resize(buf, 224, 126, roi)
    if frame_id != buf.frame_id:
      return
    if self.pool is None:
      from concurrent.futures import ThreadPoolExecutor
      self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='scene-occupancy')
    self.yield_until = stamp + MAX_AGE if self.between_detections and self.session is not None else 0.
    self.next_frame = stamp + (2.5 if self.idle_cores else .45)
    self.job = self.pool.submit(self.infer, bgr, inverse, height, roi, stamp, boot_eof, self.generation, frame_id, motion)

  def infer(self, bgr, inverse, height, roi, stamp, boot_eof, generation, frame_id=-1, motion=None):
    if self.session is None:
      if self.idle_cores:
        idle_depth_worker(self.idle_cores)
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
      options.intra_op_num_threads = min(4, len(self.idle_cores)) if self.idle_cores else 1
      if self.idle_cores:
        options.add_session_config_entry('session.dynamic_block_base', '4')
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
    from openpilot.selfdrive.ui.onroad.scene_depth import reconstruct
    cells, points, bands = reconstruct(occupied, visible_free, inverse, height, roi)
    # The detector may be processing another lens. Publish at inference completion.
    with self.lock:
      if (self.enabled and self.admitted and generation == self.generation and 0 <= camera_clock()-boot_eof*1e-9 < MAX_AGE
          and 0 <= time.monotonic()-stamp < MAX_AGE):
        tmp = PACKET.with_suffix('.tmp')
        tmp.write_text(json.dumps({'stamp': stamp, 'bootEof': boot_eof, 'frame': frame_id,
                                   'cells': cells, 'points': points, 'bands': bands, 'motion': motion}, separators=(',', ':'), allow_nan=False))
        tmp.replace(PACKET)
        self.published = True
        return True
    return False
