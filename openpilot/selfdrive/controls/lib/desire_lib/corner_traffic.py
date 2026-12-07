"""Admission for a pending lane change using complete, measured corner-radar scans."""
import math
from openpilot.selfdrive.controls.lib.cutin_helpers import SIDE_CORNER_MIN_ABS_YREL_M, SIDE_CORNER_MAX_ABS_YREL_M
from openpilot.selfdrive.controls.lib.near_radar import FRESH_NS
from openpilot.selfdrive.controls.lib.desire_lib.side_state import SIDE_LEAD_CLOSE_DREL, SIDE_LEAD_MIN_GAP_MAX, SIDE_LEAD_PROJECT_SEC


def supported(cp, enabled):
  from opendbc.car.hyundai.values import HyundaiExtFlags
  sources = HyundaiExtFlags.CORNER_RADAR_OBJECTS_180 | HyundaiExtFlags.CORNER_RADAR_OBJECTS_235
  return enabled > 0 and cp.brand == 'hyundai' and bool(cp.extFlags & sources)


class CornerTraffic:
  CLEAR_NS = 300_000_000

  def __init__(self):
    self.last_scan = 0
    self.last_publication = 0
    self.clear_since = [0, 0]
    self.clear = (None, None)
    self.approaching = {}

  def update(self, tracks, published, now, valid):
    scan = tracks.cornerScanMonoTime
    errors = tracks.errors
    if (not valid or not 0 < scan <= published <= now or now - scan > FRESH_NS or published < self.last_publication or
        errors.canError or errors.radarFault or errors.wrongConfig or errors.radarUnavailableTemporary or scan < self.last_scan):
      self.clear_since = [0, 0]
      self.clear = (None, None)
      self.approaching.clear()
      return self.clear
    if published == self.last_publication:
      return self.clear
    self.last_publication = published
    new_scan = scan != self.last_scan
    if scan - self.last_scan > FRESH_NS:
      self.clear_since = [0, 0]
      self.clear = (None, None)
      self.approaching.clear()
    dt = (scan - self.last_scan) * 1e-9
    self.last_scan = scan
    occupied = [False, False]
    candidates = {}
    for p in tracks.points:
      if not p.measured or str(p.radarSource) not in ('corner180', 'corner235'):
        continue
      # These sensors clip longitudinal range beside the car to zero. This is
      # evidence of occupancy on that side, without a signed rear range or TTC.
      if not SIDE_CORNER_MIN_ABS_YREL_M <= abs(p.yRel) <= SIDE_CORNER_MAX_ABS_YREL_M:
        continue
      side = int(p.yRel < 0)  # radar is left-positive
      if 0 <= p.dRel <= SIDE_LEAD_CLOSE_DREL:
        occupied[side] = True
      elif new_scan and SIDE_LEAD_CLOSE_DREL < p.dRel <= SIDE_LEAD_MIN_GAP_MAX:
        if not math.isfinite(p.vRel) or p.vRel >= 0 or p.dRel + p.vRel * SIDE_LEAD_PROJECT_SEC > SIDE_LEAD_CLOSE_DREL:
          continue
        key = (side, str(p.radarSource), p.trackId)
        previous = self.approaching.get(key)
        if previous is not None and 0 < previous - p.dRel <= abs(p.vRel) * dt + .5:
          occupied[side] = True
        candidates[key] = p.dRel
    if new_scan:
      self.approaching = candidates
    clear = list(self.clear)
    for i, present in enumerate(occupied):
      if present:
        self.clear_since[i] = 0
        clear[i] = False
      elif new_scan:
        self.clear_since[i] = self.clear_since[i] or scan
        if scan - self.clear_since[i] >= self.CLEAR_NS:
          clear[i] = True
    self.clear = (clear[0], clear[1])
    return self.clear
