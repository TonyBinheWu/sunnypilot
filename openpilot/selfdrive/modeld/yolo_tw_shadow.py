"""Parked replay observer. All timestamps refer to the same monotonic clock."""
import math

MS = 1_000_000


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

  def observe(self, *, frame, eof, calibration, published, deadline, resident, image, healthy, clock, wide_eof=None, wide_frame=None):
    if self.disabled or not healthy:
      self.disabled = True
      self.history = None
      return {'skip': 'offline'}
    if not calibration or frame < 0 or not 0 < eof <= published < deadline <= eof + 50*MS or published-eof > 35*MS:
      self.history = None
      return {'skip': 'late'}
    if self.last and (frame <= self.last[0] or eof <= self.last[1]):
      return {'skip': 'duplicate'}
    if self.last and eof - self.last[1] < 95*MS:
      return {'skip': 'cadence'}
    self.last = frame, eof
    result = dict(frame=frame, eof=eof, calibration=calibration, cost_ms={}, observations=[])
    finished = published
    self.slot += 1
    # Bound the shared queue to one optional graph per observation.
    construction_slot = 'construction' in self.detectors and 'construction' in self.budgets and self.slot % 4 == 0
    for name in ('road', 'wide', 'construction'):
      if name == 'construction' and 'wide' in result['cost_ms']:
        continue
      if name == 'wide' and construction_slot and finished + (self.budgets['construction']+5)*MS <= deadline:
        continue
      if name == 'wide' and (wide_frame is None or wide_frame < 0 or wide_eof is None or
                             wide_frame <= self.last_wide[0] or wide_eof <= self.last_wide[1] or
                             not 0 < wide_eof <= published or abs(wide_eof-eof) > 5*MS):
        continue
      if name != 'road' and 'road' not in result['cost_ms']:
        break
      if name not in self.detectors or finished + (self.budgets[name]+5)*MS > deadline:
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
      if cost < 0 or finished > deadline-5*MS:
        self.disabled = True
        self.history = None
        return {'skip': 'overrun', 'head': name, 'elapsed_ms': cost/MS}
      self.budgets[name] = max(self.budgets[name], cost/MS)
      result['cost_ms'][name] = cost/MS
      result['observations'].extend(objects)
      if name == 'road':
        self.history = eof, calibration, objects
    return result if result['cost_ms'] else {'skip': 'budget'}
