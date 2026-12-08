"""Display-only continuity of an observed road user on a measured radar track."""
from collections import Counter
from dataclasses import dataclass
from math import isfinite

from openpilot.common.forced_offroad import fresh
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.driving_intent import CLIPPED_CORNER_MAX_M

HOLD = 2.0  # Seconds since camera exposure, never renewed by radar alone.
RADAR_AGE = .35
KINDS = ('motorcycle', 'person')
FAULTS = ('canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary')


@dataclass(frozen=True)
class Point:
  d: float
  y: float
  v: float
  stamp: float


def measured_points(sm, now):
  if not fresh(sm, 'carState', .5, now) or not sm['carState'].canValid or sm['carState'].canTimeout:
    return {}
  points = {}
  conflicts = set()

  def add(key, d, y, v, stamp):
    if not (-26 <= d <= 110 and abs(y) <= 18 and isfinite(v)):
      return
    point = Point(d, y, v, stamp)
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
      add(f'{source}:{p.trackId}', p.dRel, -p.yRel, p.vRel, stamp)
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
    self.points = {}
    self.labels = {}
    self.exposure = None
    self.matches = {}
    self.last = None

  def resolve(self, sm, rows, exposure, now, *, valid=True):
    needs_radar = self.labels or any(row[0] in KINDS for row in rows)
    points = measured_points(sm, now) if valid and needs_radar else {}
    return self.update(rows, exposure, points, now)

  def update(self, rows, exposure, points, now):
    # A repeated camera packet cannot seed a newly reused ID.
    if self.last is None or not 0 <= now - self.last <= RADAR_AGE:
      self.labels.clear()
      self.matches.clear()
    self.last = now
    for key, (_, seen) in list(self.labels.items()):
      old, new = self.points[key], points.get(key)
      if new is not None:
        dt = new.stamp - old.stamp
        if (0 <= dt <= RADAR_AGE and 0 <= now-seen < HOLD
            and abs(new.d-old.d-old.v*dt) <= 1.1+4*dt and abs(new.y-old.y) <= .65+7*dt):
          continue
      del self.labels[key]
    self.points = points
    if exposure is not None and 0 <= now-exposure < .65 and exposure != self.exposure:
      self.matches.clear()
      if self.exposure is not None and exposure < self.exposure:
        self.labels.clear()
      self.exposure = exposure
      # Time-align longitudinal range for association only. Render measured coordinates.
      candidates = [[key for key, p in points.items() if abs(p.stamp-exposure) < RADAR_AGE
                     and abs(p.d+p.v*(exposure-p.stamp)+RADAR_TO_CAMERA-d) < 2 and abs(p.y-y) < 1.2]
                    for _, d, y, *_ in rows]
      users = Counter(key for keys in candidates for key in keys)
      for i, (row, keys) in enumerate(zip(rows, candidates, strict=True)):
        # Two physical sensors may report the same contact. Require tight agreement
        # and a unique observation in each sensor before retaining either ID.
        unique = keys and all(users[key] == 1 for key in keys)
        sources = {key.split(':')[0] for key in keys}
        same = len(keys) == len(sources) and all(
          abs(points[a].d-points[b].d) < .65 and abs(points[a].y-points[b].y) < .35 and abs(points[a].v-points[b].v) < 1.5
          for j, a in enumerate(keys) for b in keys[j+1:])
        if unique and same and row[0] in KINDS:
          key = next((k for k in keys if k in self.labels), keys[0])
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
    return [row for i, row in enumerate(rows) if i not in consumed], linked
