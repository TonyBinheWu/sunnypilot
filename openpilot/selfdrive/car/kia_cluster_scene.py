"""Map measured display objects to the physical slots of a Kia cluster."""
from bisect import bisect_right
from itertools import chain, islice
from math import isfinite

from opendbc.car.hyundai.cluster_radar import DisplayCornerReceiver, fresh_corner_scan, healthy_radar
from opendbc.car.hyundai.rear_scan import REAR_DISPLAY_LIMIT, SCAN_IDS, is_rear_scan
from opendbc.car.hyundai.values import CAR, HyundaiExtFlags, HyundaiFlags, kia_hda2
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


def auto_receivers(cp, can):
  """Only called for an enabled Kia scene with manual corner processing off."""
  if not kia_hda2(cp):
    return
  # Fingerprint identifies the layout. The receiver still requires complete
  # CRC-checked scans with progressing counters and consistent observations.
  if cp.extFlags & HyundaiExtFlags.CORNER_RADAR_OBJECTS_180:
    buses = (can.ACAN,)
    if cp.carFingerprint == CAR.KIA_EV6:
      if cp.extFlags & HyundaiExtFlags.CORNER_180_CAM:
        buses = (can.CAM,)
      elif not cp.extFlags & HyundaiExtFlags.CORNER_180_ACAN:
        buses = (can.ACAN, can.CAM)
    yield DisplayCornerReceiver(buses)
  if cp.extFlags & HyundaiExtFlags.CORNER_RADAR_OBJECTS_235:
    yield DisplayCornerReceiver((can.ACAN,), family=0x235)


REAR_ZONE = 4., 3.2         # m behind and beside us that a vehicle without a measured place is drawn at
ZONE_HOLD = 600_000_000     # ns


def has_rear_zones(cp):
  """Its rear corner radars tell only whether something is beside or behind us, no places (HDA I). The EV6 and EV9 send every object."""
  return bool(cp.carFingerprint == CAR.KIA_SORENTO_2024 and cp.flags & HyundaiFlags.CAMERA_SCC and cp.enableBsm
              and not cp.extFlags & (HyundaiExtFlags.CORNER_RADAR_OBJECTS_180 | HyundaiExtFlags.CORNER_RADAR_OBJECTS_235))


class RearZones:
  """'L' and 'R' while the rear corner radars report a vehicle there. Display only: lane changes keep the warning of the car.

  INDICATOR_*_THREE is set at any speed, the warning itself only from about 30 km/h."""
  FIELDS = {'L': ('INDICATOR_LEFT_THREE', 'INDICATOR_LEFT_FOUR', 'INDICATOR_LEFT_TWO', 'FL_INDICATOR'),
            'R': ('INDICATOR_RIGHT_THREE', 'INDICATOR_RIGHT_FOUR', 'INDICATOR_RIGHT_TWO', 'FR_INDICATOR')}

  def __init__(self):
    self.seen, self.since = {}, {}

  def update(self, parser, now):
    if parser is None or not _fresh(max(parser.ts_nanos['BLINDSPOTS_REAR_CORNERS'].values(), default=0), now, 300_000_000):
      self.seen, self.since = {}, {}
      return ()
    values = parser.vl['BLINDSPOTS_REAR_CORNERS']
    for side, fields in self.FIELDS.items():
      if any(values[field] for field in fields):
        # Two reports in a row, one alone may be noise
        if now - self.since.setdefault(side, now) >= 100_000_000:
          self.seen[side] = now
      else:
        self.since.pop(side, None)
    return tuple(side for side, last in sorted(self.seen.items()) if now - last < ZONE_HOLD)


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


def _fuse_corners(scans, points):
  """Associate one native corner per scan, in display coordinates (right positive)."""
  # Adapted from andy741217/carrotpilot radartrack 9eddcaa, SideLaneTracker.
  # Only blend fresh, located observations. Never synthesize a BCW-only range.
  remaining = list(points)
  for side, (x, y) in scans.items():
    near = [(d, r) for d, r in remaining if r*y > 0 and 1.4 <= abs(r) <= 6.3 and .3 <= abs(d) <= 15
            and abs(d-x) <= (4 if d*x > 0 else 2) and abs(r-y) <= 2.5]
    if near:
      d, r = min(near, key=lambda p: (p[0]-x)**2 + (p[1]-y)**2)
      remaining.remove((d, r))
      # Native object centres carry more weight than projected sector returns.
      # Keep the tracker's debounced quadrant until the crossing is confirmed.
      blended = (d + .6*x) / 1.6
      scans[side] = (max(.3, blended) if x > 0 else min(-.3, blended)), (r + .6*y) / 1.6
  return remaining


def scene_slots(scene, tracks, model, radar, now, boot_now=None, *, adrv_only=False, receivers=(), side_icon_spacing=False, rear_zones=()):
  if model is not None and not _fresh(model.timestampEof, now, 250_000_000):
    model = None
  candidates = []
  scans = {}
  points = []
  for receiver in receivers:
    corners = receiver.corners
    if corners.stamp and corners.stamp <= now <= corners.expires:
      points.extend((d, -y if side == 'LF' else y) for side, (d, y) in corners.neighbors.items())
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
        if (p.measured and _fresh(tracks.logMonoTime, now, 150_000_000) and -25. <= p.dRel <= 15. and abs(p.dRel) >= .3
            and 1.4 <= abs(p.yRel) <= 6.31 and (p.yRel > 0) == (p.trackId == SCAN_IDS[0])):
          side = 'L' if p.yRel > 0 else 'R'
          scans[side] = max(-REAR_DISPLAY_LIMIT, p.dRel), max(-6.3, min(6.3, -p.yRel))
    native, _ = corner_observations(data, now * 1e-9, sources=sources, include_scans=False)
    points.extend(native)
  if scans:
    points = _fuse_corners(scans, points)
  candidates.extend((d, y, 'box', True) for d, y in points)
  if radar is not None and _fresh(radar.mdMonoTime, now, 250_000_000) and healthy_radar(radar.radarErrors):
    for p in chain((radar.leadOne, radar.leadTwo), islice(radar.leadsCenter, 24), islice(radar.leadsLeft, 24), islice(radar.leadsRight, 24)):
      if p.status and (p.dRel >= 1 or (p.dRel < 0 and p.radar)):
        candidates.append((p.dRel, -p.yRel, 'box', p.radar))
  if model is not None:
    candidates.extend((p.x[0] - 1.52, p.y[0], 'box', False) for p in model.leadsV3 if p.prob > .5 and len(p.x) and len(p.y) and p.x[0] >= 1.62)
  lines = _boundaries(model) if candidates else ()
  slots = {}
  radar_slots = set()
  classified_positions = {}
  scan_classes = {}
  for d, y, kind, measured_side in candidates:
    if kind == 'box' and any(abs(d-x) < 2 and abs(y-r) < 1.2 for x, r in classified_positions.values()):
      continue
    location = _slot(d, y, lines, measured_side)
    if location is None:
      continue
    side, lateral = location
    # Match in signed metres before allocating slots. A vehicle alongside can
    # already be visible ahead while its scan is still in the rear quadrant.
    if side[0] in scans:
      x, r = scans[side[0]]
      if abs(d-x) < 2 and abs(y-r) < 1.2:
        if kind != 'box':
          score = (d-x)**2 + (y-r)**2
          if side[0] not in scan_classes or score < scan_classes[side[0]][0]:
            scan_classes[side[0]] = score, kind
        continue
    old = slots.get(side)
    if old is not None and abs(d) >= old[0]:
      continue
    slots[side] = (abs(d), lateral, kind)
    if measured_side:
      radar_slots.add(side)
    else:
      radar_slots.discard(side)
    if kind != 'box':
      classified_positions[side] = d, y
  for flank, (x, y) in scans.items():
    side = flank + ('F' if x > 0 else 'R')
    kind = scan_classes[flank][1] if flank in scan_classes and not adrv_only else 'scan'
    # A camera-confirmed neighbour competes by range. Keep radartrack's
    # five-metre advantage requirement for unclassified sector returns.
    # ADRV can filter out generic rear boxes at packing time. Don't let
    # one displace a confirmed sector track and then leave the slot empty.
    if (adrv_only and x < 0) or side not in slots or slots[side][0] - abs(x) > (0 if flank in scan_classes else 5):
      slots[side] = abs(x), abs(y), kind
      radar_slots.add(side)
  for flank in rear_zones:
    slots.setdefault(flank + 'R', (*REAR_ZONE, 'box'))
  if side_icon_spacing:
    # Match radartrack's icon placement. Apply after fusion and only to
    # side display fields, so the original measurement remains available.
    for side in radar_slots - {'FF'}:
      distance, lateral, kind = slots[side]
      slots[side] = distance, max(2.7, lateral - .5), kind
  return slots
