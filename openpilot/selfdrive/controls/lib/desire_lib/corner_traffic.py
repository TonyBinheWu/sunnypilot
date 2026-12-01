"""Admission for a pending lane change using complete, measured corner-radar scans."""
from openpilot.selfdrive.controls.lib.cutin_helpers import SIDE_CORNER_MIN_ABS_YREL_M, SIDE_CORNER_MAX_ABS_YREL_M
from openpilot.selfdrive.controls.lib.near_radar import FRESH_NS
from openpilot.selfdrive.controls.lib.desire_lib.side_state import SIDE_LEAD_CLOSE_DREL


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

  def update(self, tracks, published, now, valid):
    scan = tracks.cornerScanMonoTime
    errors = tracks.errors
    if (not valid or not 0 < scan <= published <= now or now - scan > FRESH_NS or published < self.last_publication or
        errors.canError or errors.radarFault or errors.wrongConfig or errors.radarUnavailableTemporary or scan < self.last_scan):
      self.clear_since = [0, 0]
      self.clear = (None, None)
      return self.clear
    if published == self.last_publication:
      return self.clear
    self.last_publication = published
    new_scan = scan != self.last_scan
    if scan - self.last_scan > FRESH_NS:
      self.clear_since = [0, 0]
      self.clear = (None, None)
    self.last_scan = scan
    occupied = [False, False]
    for p in tracks.points:
      if not p.measured or str(p.radarSource) not in ('corner180', 'corner235'):
        continue
      # These sensors clip longitudinal range beside the car to zero. This is
      # evidence of occupancy on that side, without a signed rear range or TTC.
      if 0 <= p.dRel <= SIDE_LEAD_CLOSE_DREL and SIDE_CORNER_MIN_ABS_YREL_M <= abs(p.yRel) <= SIDE_CORNER_MAX_ABS_YREL_M:
        occupied[int(p.yRel < 0)] = True  # radar is left-positive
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
