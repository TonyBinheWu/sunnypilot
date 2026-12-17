"""Optional CPU-only C3X/C4 image classifications. No vehicle messages, geometry, or GPU ownership."""
import json
import math
from collections import deque
from pathlib import Path
import time

from openpilot.selfdrive.ui.onroad.scene_approach import Expansion, KINDS, candidates

PACKET = Path('/dev/shm/carrot-yolo-preview.json')
LABELS = ('person', 'motorcycle', 'bicycle')
TTL = .65
MAX_PACKET_BYTES = 8192
LIVE_KINDS = (*KINDS, 'traffic light')


def live_boxes(boxes):
  """Source-image edges in ten-thousandths, independent of ground contact or expansion."""
  rows = []
  for kind, box in boxes:
    if kind not in LIVE_KINDS or len(box) != 4 or not all(map(math.isfinite, box)):
      continue
    x, y, w, h = map(float, box)
    left, top, right, bottom = (round(min(1., max(0., v)) * 10000) for v in (x, y, x+w, y+h))
    if left < right and top < bottom:
      rows.append([kind, left, top, right, bottom])
    if len(rows) == 24:
      break
  return rows


def external(model):
  return str(model.visionCompute) == 'usbGpu' and str(model.actionModelSource) == 'usbGpu'


def healthy(sm, now):
  for service, limit in (('modelV2', .15), ('deviceState', 1.5), ('carState', .25)):
    if not (sm.valid[service] and sm.alive[service] and 0 <= now-sm.logMonoTime[service]*1e-9 < limit):
      return False
  model, device, car = sm['modelV2'], sm['deviceState'], sm['carState']
  return (car.canValid and not car.canTimeout and device.started and str(device.thermalStatus) == 'green'
          and 0 < device.memoryUsagePercent < 85 and external(model)
          and 0 < model.modelExecutionTime <= .035 and model.frameDropPerc == 0)


def headroom(sm, cores, now):
  usage = sm['deviceState'].cpuUsagePercent
  if not (healthy(sm, now) and cores and min(cores) >= 0 and max(cores) < len(usage) and all(0 <= usage[c] <= 100 for c in cores)):
    return 0
  return sum(100-usage[c] for c in cores)


def available(sm, cores, now):
  return headroom(sm, cores, now) >= 150


def project_observations(items, lens, calibration, geometry):
  if geometry is None or not calibration:
    return []
  from openpilot.selfdrive.ui.onroad.scene_objects import project
  size, inverse, focal = geometry
  if inverse is None or not .5 <= calibration[-1] <= 3 or not 0 < focal < math.inf:
    return []
  points = []
  for kind, box in items:
    x, y, w, h = box
    if lens == 'wide' and math.hypot((x+w/2-.5)*size[0], (y+h-.5)*size[1]) > .6*focal:
      continue
    point = project(box, size, inverse, calibration[-1])
    if point is not None:
      points.append((kind, *point))
  return points


def read_preview(now, boot):
  try:
    with PACKET.open('rb') as src:
      row = json.loads(src.read(MAX_PACKET_BYTES))
    if (row['lens'] in ('road', 'wide') and 0 <= now-row['stamp'] < TTL and 0 <= boot-row['eof']*1e-9 < TTL
        and isinstance(row['labels'], list)):
      return tuple(k for k in LABELS if k in row['labels'])
  except (OSError, ValueError, KeyError, TypeError):
    pass
  return None


def yolo_signal(now, boot):
  """Presence and housing orientation only. A 2-D box supplies neither depth nor colour."""
  try:
    with PACKET.open('rb') as src:
      row = json.loads(src.read(MAX_PACKET_BYTES))
    age, exposure = now-row['stamp'], boot-row['eof']*1e-9
    if row['lens'] not in ('road', 'wide') or not (0 <= age < TTL and 0 <= exposure < TTL):
      return None
    width, height = row['imageSize']
    if not (0 < width <= 8192 and 0 < height <= 8192):
      return None
    boxes = row['imageBoxes'] if row['lens'] == 'road' else row.get('wideSignals', [])
    for kind, lft, top, right, bottom in boxes[:24]:
      if kind == 'traffic light' and 0 <= lft < right <= 10000 and 0 <= top < bottom <= 10000:
        return (right-lft)*width > (bottom-top)*height, TTL-max(age, exposure)
  except (OSError, ValueError, KeyError, TypeError, OverflowError):
    pass
  return None


class Preview:
  """One outstanding inference at most. Inherit sceneobjectd's little cores and nice +15."""
  def __init__(self, cores, *, c4=False):
    self.cores = tuple(cores)
    self.c4 = c4
    self.reduced = False
    self.fast_streak = self.light_count = 0
    self.reduced_count = self.late_count = 0
    self.pool = self.future = self.detect = None
    self.disabled = self.discard = False
    self.next_at = self.idle_since = 0.
    self.lens = 'road'
    self.last_frame = None
    self.expansion = Expansion()
    self.followups = 0
    self.good = 0
    self.submitted = self.published = self.overruns = 0
    self.report_at = self.last_ms = 0.
    self.costs = deque(maxlen=3)
    self.dispatch_at = -math.inf
    self.recent = deque(maxlen=48)
    self.interval = .5

  def infer(self, image, lens, frame_id, stamp, eof, calibration, geometry=None):
    if self.detect is None:
      from openpilot.selfdrive.ui.onroad.scene_yolox import YoloDetector
      detector = YoloDetector(side=(256, 160), threshold=.45, adapt_to_budget=True)

      def detect(bgr):
        # Only this worker touches the session, and only between requests.
        detector.set_preview_size(self.reduced)
        return detector.detect(bgr)

      self.detect = detect
    start = time.monotonic()
    boxes = self.detect(image)
    labels = [kind for kind in LABELS if any(name == kind and all(math.isfinite(v) for v in box) for name, box in boxes)]
    items = candidates(boxes)
    points = project_observations(items, lens, calibration, geometry)
    visible = live_boxes(boxes)
    return {'wideSignals': [b for b in visible if b[0] == 'traffic light'] if lens == 'wide' else [],
            'imageBoxes': visible if lens == 'road' else [], 'imageSize': [image.shape[1], image.shape[0]],
            'candidates': items, 'points': points, 'lens': lens, 'frame': frame_id, 'stamp': stamp, 'eof': eof,
            'calibration': calibration, 'labels': labels, 'inference_ms': round((time.monotonic()-start)*1000, 2)}

  def tick(self, sm, frame=None):
    if self.disabled:
      return
    try:
      self.update(sm, frame)
      now = time.monotonic()
      if now >= self.report_at or self.disabled:
        self.report_at = now + 2.
        status = PACKET.with_suffix('.status')
        try:
          status.write_text(json.dumps(dict(at=now, backend='cpu', submitted=self.submitted, published=self.published,
                                            hz_10s=sum(now-10 < t <= now for t in self.recent)/10,
                                            reduced=self.reduced, reduced_count=self.reduced_count, late_count=self.late_count, light_count=self.light_count,
                                            interval_ms=round(self.interval*1000), last_ms=self.last_ms, disabled=self.disabled, overruns=self.overruns)))
        except OSError:
          pass
    except Exception:
      # Optional ONNX/provider faults must not terminate the existing display pipeline.
      self.disabled = True
      self.close()
      import logging
      logging.getLogger(__name__).exception('YOLO preview unavailable')

  def close(self):
    if self.pool is not None:
      self.pool.shutdown(wait=False, cancel_futures=True)
    self.pool = self.future = self.detect = None

  def select_size(self, reduced):
    if self.c4 and self.reduced != reduced:
      self.reduced = reduced
      self.fast_streak = self.followups = 0
      self.costs.clear()
      # A change in sampling can grow a box even if the object did not move.
      self.expansion.previous = None

  def update(self, sm, frame):
    from openpilot.selfdrive.ui.onroad.scene_occupancy import camera_clock
    now = time.monotonic()
    if not healthy(sm, now):
      self.good = 0
      self.discard = True
      self.fast_streak = 0
      self.costs.clear()
      self.expansion.previous = None
      # Avoid repeatedly loading ONNX during short CPU spikes. Stop
      # dispatch immediately and release the idle session on loss of USB.
      if not self.idle_since:
        self.idle_since = now
      self.next_at = max(self.next_at, now + .5)
      lost = not sm.valid['modelV2'] or not sm.alive['modelV2'] or not external(sm['modelV2'])
      if lost and self.pool is not None:
        PACKET.unlink(missing_ok=True)
      if (lost or now-self.idle_since > 3.) and (self.future is None or self.future.done()):
        self.close()
      return
    self.idle_since = 0.
    model_frame = sm['modelV2'].frameId
    if self.last_frame != model_frame:
      self.good += 1
      self.last_frame = model_frame
    if self.future is not None:
      if not self.future.done():
        return
      row = self.future.result()
      self.future = None
      self.last_ms = row['inference_ms']
      if self.last_ms > 200:
        # Never publish late work. Two bounded retries after a quiet
        # period, then latch off for persistent overload.
        self.expansion.previous = None
        self.costs.clear()
        self.overruns += 1
        self.late_count += 1
        self.fast_streak = 0
        self.select_size(True)
        self.good = 0
        self.next_at = now + 5*self.overruns
        if self.overruns >= 3:
          self.disabled = True
          self.close()
        return
      self.overruns = 0
      if not self.discard and 0 <= now-row['stamp'] < TTL and 0 <= camera_clock()-row['eof']*1e-9 < TTL:
        # Bounded same-lens follow-ups use existing slots, never extra inferences.
        row['expanding_shadow'] = self.expansion.observe(row)
        row['model_frame_at_dispatch'] = self.dispatch_model_frame
        if row.pop('candidates') and row['calibration'] and self.followups < 2:
          self.lens = row['lens']
          self.followups += 1
        else:
          self.followups = 0
        tmp = PACKET.with_suffix('.tmp')
        tmp.write_text(json.dumps(row, allow_nan=False))
        tmp.replace(PACKET)
        self.published += 1
        self.recent.append(now)
        self.costs.append(self.last_ms)
        self.fast_streak = self.fast_streak + 1 if self.last_ms <= 90 else 0
        if self.last_ms > 135:
          self.select_size(True)
      else:
        self.fast_streak = 0
        self.costs.clear()
    # CPU headroom gates dispatch, not the cheap read of a completed
    # observation. The inference itself can raise the next CPU sample.
    if (self.good < 3 or frame is None or now < self.next_at
        or not 0 <= now-frame.stamp < .15 or not 0 <= camera_clock()-frame.boot_eof*1e-9 < .15):
      return
    # Speed up only after three timely publications. Reserve two little cores
    # for the faster tier and budget at most 30% of one core using peak time.
    spare = headroom(sm, self.cores, now)
    light = spare < 150
    # C4 only: use a warm session for a smaller frame in a quiet model
    # window. Keep at least 1.25 cores spare before dispatch. No cold load,
    # retry, burst or long gap qualifies on this budget.
    if light and not (self.c4 and spare >= 125 and self.good >= 10 and self.pool is not None
                      and self.recent and now-self.recent[-1] <= 2. and not self.overruns
                      and 0 < self.last_ms <= 135 and sm['modelV2'].modelExecutionTime <= .027):
      return
    self.interval = .75 if light else .5
    if now-self.dispatch_at > 2. or spare < 200 or sm['modelV2'].modelExecutionTime > .032:
      self.fast_streak = 0
      self.costs.clear()
    elif self.reduced and self.fast_streak >= 3:
      self.select_size(False)
    if len(self.costs) == 3:
      self.interval = min(.5, max(.25, max(self.costs)/300))
    elapsed = now - self.dispatch_at
    if elapsed < self.interval:
      return
    if frame.name != self.lens:
      # Start the lens preference window at the due time. A busy period
      # must not cost another full cycle when headroom finally returns.
      if elapsed < self.interval + .12:
        return
      self.followups = 0
    if light:
      self.select_size(True)
      self.light_count += 1
    if self.pool is None:
      from concurrent.futures import ThreadPoolExecutor
      self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='yolo-display')
    self.discard = False
    self.dispatch_model_frame = model_frame
    geometry = (frame.size, frame.inverse, frame.focal_length) if getattr(frame, 'inverse', None) is not None else None
    self.future = self.pool.submit(self.infer, frame.image.copy(), frame.name, frame.frame, frame.stamp, frame.boot_eof,
                                   frame.calibration, geometry)
    self.dispatch_at = now
    frame.preview_requested = True
    self.submitted += 1
    self.reduced_count += int(self.reduced)
    self.lens = 'wide' if frame.name == 'road' else 'road'
