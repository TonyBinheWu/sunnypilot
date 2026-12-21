"""Map measured display objects to the physical slots of a Kia cluster."""
from bisect import bisect_right
from itertools import chain, islice
from math import isfinite

from opendbc.car.hyundai.cluster_radar import fresh_corner_scan, healthy_radar
from opendbc.car.hyundai.rear_scan import SCAN_IDS, is_rear_scan
from opendbc.car.hyundai.values import HyundaiFlags
from openpilot.common.params import UnknownKeyName
from openpilot.selfdrive.ui.driving_intent import corner_observations


def enabled(cp, params):
  has_display_route = cp.flags & (HyundaiFlags.CAMERA_SCC | HyundaiFlags.CANFD_HDA2)
  if (cp.passive or not cp.openpilotLongitudinalControl or cp.brand != 'hyundai' or not cp.carFingerprint.startswith('KIA_')
      or not cp.flags & HyundaiFlags.CANFD or not has_display_route):
    return False
  try:
    return params.get('KiaClusterSceneObjects', return_default=True)
  except UnknownKeyName:
    return False


def _fresh(stamp, now, ttl):
  return stamp > 0 and 0 <= now - stamp < ttl


def _boundaries(model):
  if model is None or len(model.laneLines) != 4 or len(model.laneLineProbs) != 4:
    return ()
  lines = []
  for line, prob in zip(model.laneLines, model.laneLineProbs, strict=True):
    if prob >= .5 and 2 <= len(line.x) == len(line.y) <= 64:
      xs, ys = tuple(line.x), tuple(line.y)
      if all(map(isfinite, (*xs, *ys))) and all(a < b for a, b in zip(xs, xs[1:])):
        lines.append((xs, ys))
        continue
    lines.append(((), ()))
  return lines


def _slot(d, y, lines, measured_side=False):
  if not (isfinite(d) and abs(y) <= 12.7):
    return None
  if d < 0:
    # The rear slots have no rear-centre counterpart and reserve the end of their range.
    if .1 <= -d <= 24.8 and 1.25 <= abs(y) <= 6.3:
      return ('LR' if y < 0 else 'RR'), abs(y)
    return None
  if not .1 <= d <= 110:
    return None
  x = d + 1.52  # model lane geometry is camera-relative
  bounds = []
  for xs, ys in lines:
    if xs and xs[0] <= x <= xs[-1]:
      i = min(bisect_right(xs, x), len(xs) - 1)
      bounds.append(ys[i-1] + (ys[i]-ys[i-1]) * (x-xs[i-1]) / (xs[i]-xs[i-1]))
    else:
      bounds.append(None)
  for side, left, right in zip(('LF', 'FF', 'RF'), bounds, bounds[1:]):
    if (left is not None and right is not None and 2.4 <= right-left <= 5
        and left + .3 < y < right - .3):
      if side == 'FF':
        return side, y - (left+right)/2
      if (side == 'LF' and y < -.1) or (side == 'RF' and y > .1):
        return side, abs(y)
  # An outer stripe often falls outside the camera view during an overtake.
  # Bound measured radar positions by the two visible ego stripes at this range.
  if measured_side and len(bounds) == 4:
    outer_left, left, right, outer_right = bounds
    if left is not None and right is not None and 2.4 <= right - left <= 5:
      width = right - left
      if outer_left is None and y < 0 and left - width + .3 < y < left - .3:
        return 'LF', abs(y)
      if outer_right is None and y > 0 and right + .3 < y < right + width - .3:
        return 'RF', abs(y)
  # At parking distances the immediate physical front and flanks are meaningful
  # even without painted lanes. Do not extrapolate this corridor down the road.
  if d <= 6 and not any(b is not None for b in bounds):
    if abs(y) <= 1:
      return 'FF', y
    if 1.5 <= abs(y) <= 5.5:
      return ('LF' if y < 0 else 'RF'), abs(y)
  return None


def scene_slots(scene, tracks, model, radar, now, boot_now=None, *, adrv_only=False):
  if model is not None and not _fresh(model.timestampEof, now, 250_000_000):
    model = None
  candidates = []
  scans = {}
  if scene is not None and scene.valid and _fresh(scene.logMonoTime, now, 650_000_000):
    observations = scene.drivingSceneObjects
    if boot_now is None or _fresh(observations.exposureBootNanos, boot_now, 650_000_000):
      for p in islice(observations.objects, 24):
        kind = str(p.kind)
        # An unsupported camera class cannot occupy an ADRV slot. Let a
        # measured radar contact, or another encodable vehicle, compete for it.
        if adrv_only and kind in ('bicycle', 'motorcycle', 'person'):
          continue
        if kind in ('car', 'van', 'bus', 'truck', 'motorcycle', 'bicycle', 'person') and 1.62 <= p.forward <= 65:
          candidates.append((p.forward - 1.52, p.right, kind, False))
  if tracks is not None and tracks.valid and _fresh(tracks.logMonoTime, now, 350_000_000):
    # Old records have only the publication time. Clock-aware producers use zero to
    # report an incomplete scan. A positive timestamp is always checked.
    data = tracks.liveTracks
    legacy = not data.hasCornerScanClock and not data.cornerScanMonoTime
    sources = ('corner235', 'corner180', 'corner430') if legacy or fresh_corner_scan(tracks, now) else ('corner430',)
    if data.hasDisplayData and healthy_radar(data.errors):
      for p in data.displayPoints:
        if not is_rear_scan(p):
          continue
        if (p.measured and _fresh(tracks.logMonoTime, now, 150_000_000) and .3 <= abs(p.dRel) <= 15
            and 1.4 <= abs(p.yRel) <= 6.31 and (p.yRel > 0) == (p.trackId == SCAN_IDS[0])):
          side = ('L' if p.yRel > 0 else 'R') + ('F' if p.dRel > 0 else 'R')
          scans[side] = abs(p.dRel), min(6.3, abs(p.yRel)), 'scan'
    points, _ = corner_observations(data, now * 1e-9, sources=sources, include_scans=False)
    candidates.extend((d, y, 'box', True) for d, y in points)
  if radar is not None and _fresh(radar.mdMonoTime, now, 250_000_000) and healthy_radar(radar.radarErrors):
    for p in chain((radar.leadOne, radar.leadTwo), islice(radar.leadsCenter, 24), islice(radar.leadsLeft, 24), islice(radar.leadsRight, 24)):
      if p.status and (p.dRel >= 1 or (p.dRel < 0 and p.radar)):
        candidates.append((p.dRel, -p.yRel, 'box', p.radar))
  if model is not None:
    candidates.extend((p.x[0] - 1.52, p.y[0], 'box', False) for p in model.leadsV3 if p.prob > .5 and len(p.x) and len(p.y) and p.x[0] >= 1.62)
  lines = _boundaries(model) if candidates else ()
  slots = {}
  classified_positions = {}
  for d, y, kind, measured_side in candidates:
    if kind == 'box' and any(abs(d-x) < 2 and abs(y-r) < 1.2 for x, r in classified_positions.values()):
      continue
    location = _slot(d, y, lines, measured_side)
    if location is None:
      continue
    side, lateral = location
    old = slots.get(side)
    if old is not None and abs(d) >= old[0]:
      continue
    slots[side] = (abs(d), lateral, kind)
    if kind != 'box':
      classified_positions[side] = d, y
  for side, scan in scans.items():
    # Native objects win ties. A distant object must not hide a passing car.
    if side not in slots or (slots[side][2] == 'box' and slots[side][0] - scan[0] > 5):
      slots[side] = scan
  return slots
