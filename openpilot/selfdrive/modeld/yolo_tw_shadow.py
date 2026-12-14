"""Parked replay observer. All timestamps refer to the same monotonic clock."""
import math

MS = 1_000_000
PRIMARY_MS = 35
SHADOW_MS = PRIMARY_MS - 1
FRAME_RESERVE_MS = 5
MULTI_HEAD_MIN_MS = 5
COST_MARGIN = 1.25


def annotate(boxes, image, previous):
  from openpilot.selfdrive.ui.onroad.scene_signals import lamp_sample
  observations = []
  for kind, box in boxes:
    x, y, w, h = map(float, box)
    if not all(math.isfinite(i) for i in (x, y, w, h)) or not (0 < w <= 1 and 0 < h <= 1 and x < 1 and y < 1 and x+w > 0 and y+h > 0):
      continue
    obs = dict(kind=kind, box=[x, y, w, h])
    if kind == 'traffic light':
      obs['lamp'] = lamp_sample(image, box)[0] if image is not None and min(x, y, 1-x-w, 1-y-h) >= 0 else 'unknown'
    observations.append(obs)

  # Only unique, isolated matches. An image-plane trend cannot establish lane membership or TTC.
  for obj in observations:
    kind = obj['kind']
    if kind not in ('motorcycle', 'person'):
      continue
    x, y, w, h = obj['box']
    cx = x + w/2
    matches = []
    for old in previous:
      if old['kind'] != kind:
        continue
      a, b, c, d = old['box']
      if .65 < h/d < 1.6 and abs(y+h-b-d) < .07 and abs(cx-a-c/2) < .14:
        matches.append(a + c/2)
    if len(matches) != 1 or sum(o['kind'] == kind for o in observations) != 1:
      continue
    if abs(matches[0] - .5) - abs(cx - .5) < .025:
      continue
    if kind == 'person':
      obj['trend'] = 'person_toward_image_center'
    else:
      cars = [o['box'] for o in observations if o['kind'] in ('car', 'bus', 'truck')]
      near = [(a, a+c) for a, b, c, d in cars if abs(b+d-y-h) < .15]
      if any(0 < cx-right < .2 for _, right in near) and any(0 < left-cx < .2 for left, _ in near):
        obj['trend'] = 'motorcycle_in_image_gap'
  return observations


class Shadow:
  """Simulate admission after primary publication. No queue or live modeld calls."""
  def __init__(self, detectors, budgets_ms):
    self.detectors = detectors
    self.budgets = budgets_ms.copy()
    self.last = self.history = None
    self.disabled = False
    self.last_wide = (-1, 0)
    self.slot = 0

  def observe(self, *, frame, eof, calibration, published, deadline, resident, image, healthy, clock, wide_eof=None, wide_frame=None, upload=None):
    if self.disabled or not healthy:
      self.disabled = True
      self.history = None
      return {'skip': 'offline'}
    if not calibration or frame < 0 or not 0 < eof <= published < deadline <= eof + 50*MS or published-eof > PRIMARY_MS*MS:
      self.history = None
      return {'skip': 'late'}
    if self.last and (frame <= self.last[0] or eof <= self.last[1]):
      return {'skip': 'duplicate'}
    if self.last and eof - self.last[1] < 95*MS:
      return {'skip': 'cadence'}
    cutoff = min(eof + SHADOW_MS*MS, deadline - FRAME_RESERVE_MS*MS)
    finished = published

    def fits(name, extra=0):
      budget = self.budgets.get(name)
      return (name in self.detectors and isinstance(budget, (float, int)) and math.isfinite(budget)
              and 0 < budget <= (cutoff-finished)/MS - extra)

    # Don't even stage a replay tensor for skipped frames. An already-resident
    # pair has no additional transfer. Never launch a graph after a slow copy.
    staging = self.budgets.get('upload', 0) if upload is not None else 0
    if not math.isfinite(staging) or staging < 0 or not fits('road', staging):
      return {'skip': 'budget'}
    upload_ns = 0
    if upload is not None:
      start = clock()
      try:
        resident = upload()
      except Exception:
        self.disabled = True
        self.history = None
        return {'skip': 'upload_failed'}
      upload_ns = clock()-start
      finished += upload_ns
      if upload_ns < 0 or finished > cutoff:
        self.disabled = True
        self.history = None
        return {'skip': 'overrun', 'head': 'upload', 'elapsed_ms': upload_ns/MS}
      self.budgets['upload'] = max(staging, COST_MARGIN * upload_ns/MS)
      if not fits('road'):
        return {'skip': 'budget', 'upload_ms': upload_ns/MS}
    multi_head = cutoff - finished >= MULTI_HEAD_MIN_MS*MS
    self.last = frame, eof
    result = dict(frame=frame, eof=eof, calibration=calibration, cost_ms={}, observations=[], upload_ms=upload_ns/MS)
    self.slot += int(multi_head)
    # Bound the shared queue to one optional graph per observation.
    construction_slot = self.slot % 4 == 0
    for name in ('road', 'wide', 'construction'):
      if name != 'road' and not multi_head:
        break
      if name == 'construction' and 'wide' in result['cost_ms']:
        continue
      if name == 'wide' and construction_slot and fits('construction'):
        continue
      if name == 'wide' and (wide_frame is None or wide_frame < 0 or wide_eof is None or
                             wide_frame <= self.last_wide[0] or wide_eof <= self.last_wide[1] or
                             not 0 < wide_eof <= published or abs(wide_eof-eof) > 5*MS):
        continue
      if name != 'road' and 'road' not in result['cost_ms']:
        break
      if not fits(name):
        continue
      started = clock()
      try:
        boxes = self.detectors[name](resident)
        previous = []
        if name == 'road' and self.history:
          stamp, calib, objects = self.history
          if calibration == calib and eof-stamp <= 180*MS:
            previous = objects
        objects = annotate(boxes, None if name == 'wide' else image, previous)
        if name == 'wide':
          self.last_wide = wide_frame, wide_eof
          result.update(wide_frame=wide_frame, wide_eof=wide_eof)
          for obj in objects:
            obj['lens'] = 'wide'
      except Exception:
        self.disabled = True
        self.history = None
        return {'skip': 'detector_fault', 'head': name}
      cost = clock() - started
      finished += cost
      if cost < 0 or finished > cutoff:
        self.disabled = True
        self.history = None
        return {'skip': 'overrun', 'head': name, 'elapsed_ms': cost/MS}
      self.budgets[name] = max(self.budgets[name], COST_MARGIN * cost/MS)
      result['cost_ms'][name] = cost/MS
      result['observations'].extend(objects)
      if name == 'road':
        self.history = eof, calibration, objects
    return result if result['cost_ms'] else {'skip': 'budget'}


def local_detector():
  from openpilot.selfdrive.ui.onroad.scene_yolox import YoloDetector
  return YoloDetector(side=416, adapt_to_budget=True).detect


class ReplayRouter:
  """Offline session. Never call from the driving worker or its response thread."""
  def __init__(self, gpu, factory=local_detector):
    self.gpu, self.factory = gpu, factory
    self.cpu = self.reason = self.last = self.last_cpu = None
    self.stable = 0
    self.stopped = gpu is None or not gpu.detectors.get('road')

  @classmethod
  def start(cls, create_gpu, *, connected):
    if not connected:
      return cls(None)
    try:
      return cls(create_gpu())
    except Exception:
      session = cls(None)
      session.stopped = False
      session.trip('gpu_load_failed')
      return session

  def trip(self, reason):
    self.reason = reason
    self.gpu = None
    self.stable = 0

  def observe(self, *, upload, primary_ok, cpu_spare, healthy, frame, eof, published, deadline, calibration, image, clock, **wide):
    if self.stopped or not healthy:
      self.stopped = True
      self.cpu = self.gpu = None
      return {'skip': 'offline'}
    if not calibration or frame < 0 or eof <= 0:
      self.stable = 0
      return {'skip': 'invalid'}
    if self.last and (frame <= self.last[0] or eof <= self.last[1]):
      return {'skip': 'duplicate'}
    if self.last and (eof-self.last[1] > 100*MS or calibration != self.last[2]):
      self.stable = 0
    self.last = frame, eof, calibration
    if not primary_ok or not eof <= published <= eof+PRIMARY_MS*MS or not published < deadline <= eof+50*MS:
      self.trip('primary_unavailable' if not primary_ok else 'primary_late')
      return {'skip': self.reason}
    if self.gpu is not None:
      row = self.gpu.observe(frame=frame, eof=eof, calibration=calibration, published=published, deadline=deadline,
                             resident=None, upload=upload, image=image, healthy=True, clock=clock, **wide)
      if row.get('skip') in ('detector_fault', 'overrun', 'upload_failed'):
        self.trip(row['skip'])
      return dict(row, backend='gpu')
    if not cpu_spare or image is None:
      self.stable = 0
      return {'skip': 'cpu_unavailable'}
    self.stable += 1
    if self.stable < 3:
      return {'skip': 'recovering'}
    if self.last_cpu is not None and eof-self.last_cpu < 500*MS:
      return {'skip': 'cadence'}
    self.last_cpu = eof
    try:
      start = clock()
      if self.cpu is None:
        self.cpu = self.factory()
      observations = annotate(self.cpu(image), image, [])
      elapsed = clock()-start
      if not 0 <= elapsed <= 200*MS:
        self.stopped, self.cpu = True, None
        return {'skip': 'cpu_overrun', 'elapsed_ms': elapsed/MS}
    except Exception:
      self.stopped, self.cpu = True, None
      return {'skip': 'cpu_fault'}
    return dict(backend='cpu', fallback=self.reason, cost_ms={'road': elapsed/MS}, observations=observations,
                frame=frame, eof=eof, calibration=calibration)
