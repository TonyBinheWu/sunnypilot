"""Display-only continuity of an observed road user on a measured radar track."""
from collections import Counter, deque
from dataclasses import dataclass
from math import isfinite

from opendbc.car.hyundai.rear_scan import SURROUND_X
from openpilot.common.forced_offroad import fresh
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.driving_intent import CLIPPED_CORNER_MAX_M

HOLD = 2.0  # Seconds since camera exposure, never renewed by radar alone.
RADAR_AGE = .35
PASSES = 5.     # m/s towards or away from us: a rail passes the place of a car that keeps pace with us in one picture
TOGETHER = 6.   # m that both have to come closer together before they are one, more than the camera and the match are off
KINDS = ('motorcycle', 'person', 'bicycle', 'car', 'van', 'truck', 'bus')
TOLD = .5       # s that the car's own camera has to call it a two-wheeler
TWO_WHEELER = 3
ONE = 1.6, .9   # m along and across: the same object from the front radar and the car's camera
# The strength of the echo does not tell them apart: on five of our drives it took cars for two-wheelers and found none of the real ones.
FAULTS = ('canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary')


@dataclass(frozen=True)
class Point:
  d: float
  y: float
  v: float
  stamp: float
  told: int = 0  # what the car's own camera calls it


def measured_points(sm, now):
  if not fresh(sm, 'carState', .5, now) or not sm['carState'].canValid or sm['carState'].canTimeout:
    return {}
  points = {}
  conflicts = set()

  def add(key, d, y, v, stamp, told=0):
    if not (SURROUND_X[0] <= d <= 110 and abs(y) <= 18 and isfinite(v)):
      return
    point = Point(d, y, v, stamp, told)
    if key in points and points[key] != point:
      conflicts.add(key)
    points[key] = point

  if sm.seen.get('liveTracks', False):
    if not fresh(sm, 'liveTracks', RADAR_AGE, now):
      return {}
    data = sm['liveTracks']
    if any(getattr(data.errors, flag) for flag in FAULTS):
      return {}
    scan = data.cornerScanMonoTime * 1e-9
    for p in data.displayPoints if data.hasDisplayData else data.points:
      source, stamp = str(p.radarSource), sm.logMonoTime['liveTracks'] * 1e-9
      if not p.measured or source not in ('frontRadar', 'corner180', 'corner235', 'corner430'):
        continue
      if source in ('corner180', 'corner235'):
        if 0 <= p.dRel <= CLIPPED_CORNER_MAX_M:
          continue
        if scan:
          stamp = min(scan, stamp)
          if not 0 <= now - scan < RADAR_AGE or now - stamp >= RADAR_AGE:
            continue
      add(f'{source}:{p.trackId}', p.dRel, -p.yRel, p.vRel, stamp, int(getattr(p, 'objectKind', 0)))
  elif fresh(sm, 'radarState', RADAR_AGE, now):
    data = sm['radarState']
    if not any(getattr(data.radarErrors, flag) for flag in FAULTS):
      for group in ((data.leadOne, data.leadTwo), data.leadsLeft, data.leadsCenter, data.leadsRight):
        for p in group:
          if p.status and p.radar and p.radarTrackId > 0:
            add(f'radar:{p.radarTrackId}', p.dRel, -p.yRel, p.vRel, sm.logMonoTime['radarState'] * 1e-9)
  for key in conflicts:
    del points[key]
  return points


class RadarClasses:
  def __init__(self):
    self.history = deque(maxlen=24)
    self.since = {}
    self.points = {}
    self.labels = {}
    self.exposure = None
    self.matches = {}
    self.trials = {}  # key -> (since when the target is known, how far it was when they met first)
    self.last = None
    self.called = {}  # key -> since when the car's camera calls it a two-wheeler

  def resolve(self, sm, rows, exposure, now, *, valid=True):
    points = measured_points(sm, now) if valid else {}
    return self.update(rows, exposure, points, now, sm['carState'].vEgo if points else None)

  def _together(self, key, d, v, since, v_ego):
    """Whether the camera has followed a target that does not keep its distance to us for long enough."""
    if v_ego is None or abs(v) < PASSES or key in self.labels:
      return True
    if self.trials.get(key, (None,))[0] != since:
      self.trials[key] = since, d
    return abs(d - self.trials[key][1]) >= TOGETHER

  def update(self, rows, exposure, points, now, v_ego=None):
    # A repeated camera packet cannot seed a newly reused ID.
    if self.last is None or not 0 <= now - self.last <= RADAR_AGE:
      self.labels.clear()
      self.matches.clear()
      self.trials.clear()
      self.history.clear()
      self.points = {}
      self.called = {}
    self.last = now
    since = {}
    for key, new in points.items():
      old = self.points.get(key)
      dt = new.stamp-old.stamp if old else -1.
      continuous = old is not None and 0 <= dt <= RADAR_AGE and abs(new.d-old.d-old.v*dt) <= 1.1+4*dt and abs(new.y-old.y) <= .65+7*dt
      since[key] = self.since[key] if continuous else now
      if not continuous:
        self.labels.pop(key, None)
    self.since = since
    self.labels = {key: label for key, label in self.labels.items() if key in points and 0 <= now-label[1] < HOLD}
    self.points = points
    self.trials = {key: trial for key, trial in self.trials.items() if since.get(key) == trial[0]}
    scan = (now, points, since)
    if not self.history or now-self.history[-1][0] >= .045:
      self.history.append(scan)
    if exposure is not None and 0 <= now-exposure < .65 and exposure != self.exposure:
      self.matches.clear()
      if self.exposure is not None and exposure < self.exposure:
        self.labels.clear()
      self.exposure = exposure
      # Time-align longitudinal range for association only. Render measured coordinates.
      _, observed, observed_since = min((*self.history, scan), key=lambda sample: abs(sample[0]-exposure))
      candidates = [[key for key, p in observed.items() if abs(p.stamp-exposure) < RADAR_AGE
                     and abs(p.d+p.v*(exposure-p.stamp)+RADAR_TO_CAMERA-d) < 2 and abs(p.y-y) < 1.2]
                    for _, d, y, *_ in rows]
      users = Counter(key for keys in candidates for key in keys)
      for i, (row, keys) in enumerate(zip(rows, candidates, strict=True)):
        # Two physical sensors may report the same contact. Require tight agreement
        # and a unique observation in each sensor before retaining either ID.
        unique = keys and all(users[key] == 1 for key in keys)
        sources = {key.split(':')[0] for key in keys}
        same = len(keys) == len(sources) and all(
          abs(observed[a].d-observed[b].d) < .65 and abs(observed[a].y-observed[b].y) < .35 and abs(observed[a].v-observed[b].v) < 1.5
          for j, a in enumerate(keys) for b in keys[j+1:])
        continuous = [k for k in keys if k in since and since[k] == observed_since[k]]
        if unique and same and continuous and row[0] in KINDS and all(
            [self._together(k, observed[k].d, observed[k].v, since[k], v_ego) for k in continuous]):
          key = next((k for k in continuous if k in self.labels), continuous[0])
          for other in keys:
            if other != key:
              self.labels.pop(other, None)
          self.matches[i] = key
          self.labels[key] = row[0], exposure
        else:
          for key in keys:
            self.labels.pop(key, None)

    linked = []
    consumed = set()
    for key, (kind, seen) in self.labels.items():
      p = points[key]
      heading = None
      for i, row in enumerate(rows):
        if self.matches.get(i) == key and exposure == seen and row[0] == kind:
          consumed.add(i)
          heading = row[3]
          break
      lifetime = min(seen + HOLD, p.stamp + RADAR_AGE) - now
      if lifetime > 0:
        linked.append((kind, p.d + RADAR_TO_CAMERA, p.y, heading, key, int(lifetime * 1000), p.v))
    rows = [row for i, row in enumerate(rows) if i not in consumed]
    return rows, linked + self._two_wheelers(points, linked, rows, now)

  def _two_wheelers(self, points, linked, rows, now):
    """The ones that our detector misses."""
    self.called = {key: self.called.get(key, now) for key, p in points.items() if p.told == TWO_WHEELER and p.d > 0}
    named = [(row[1] - RADAR_TO_CAMERA, row[2]) for row in (*linked, *rows)]
    found = []
    for key, since in self.called.items():
      if now - since < TOLD:
        continue
      p = points[key]
      # The front radar measures the distance better and has the number that the screens know
      same = [(abs(q.d - p.d), other) for other, q in points.items() if other.startswith('frontRadar:') and abs(q.d - p.d) < ONE[0] and abs(q.y - p.y) < ONE[1]]
      key = min(same)[1] if same else key
      p = points[key]
      if any(abs(d - p.d) < 3. and abs(y - p.y) < 1.5 for d, y in named):
        continue
      named.append((p.d, p.y))
      found.append(('motorcycle', p.d + RADAR_TO_CAMERA, p.y, None, key, max(1, int((p.stamp + RADAR_AGE - now) * 1000)), p.v))
    return found
