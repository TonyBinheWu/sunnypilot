"""Read-only EV6 scan-frame zone estimate. No vehicle-frame coordinates or CAN output."""
from collections import deque

from openpilot.system.manager.ev6_research.rear_track import MS, TTL
from openpilot.system.manager.ev6_research.sector_geometry import project_sector

ACQUIRE_NS = 180 * MS
WINDOW_NS = 250 * MS
MIN_SCANS = 4
SWITCH_NS = 250 * MS
MAX_STEP_NS = 85 * MS


class LeftZone:
  """Debounce a change of side of the scan origin, separately from track expiry."""

  def __init__(self):
    self.scans = deque()
    self.clear()

  def clear(self):
    self.scans.clear()
    self.ready = False
    self.start = self.last = None
    self.raw = self.stable = None
    self.pending_since = None

  def observe(self, row):
    if not row or row["state"] not in ("bcw", "follow"):
      self.clear()
      return
    t = row["t"]
    if self.start != row["start"] or (self.last is not None and (t < self.last or t-self.last >= TTL)):
      self.clear()
    if t == self.last:
      return  # A repeated snapshot is not another detection.
    if self.last is not None and t-self.last > MAX_STEP_NS:
      self.pending_since = None
    point = project_sector("L", row["slot"], row["sample_raw"])
    if point is None:
      self.clear()
      return
    self.start, self.last = row["start"], t
    # Only count actual samples. C4 refreshes, BCW updates and held positions
    # cannot mature a short track. Zone changes keep their own timer below.
    if not self.ready:
      self.scans.append(t)
      while t-self.scans[0] > WINDOW_NS:
        self.scans.popleft()
      self.ready = len(self.scans) >= MIN_SCANS and t-self.scans[0] >= ACQUIRE_NS
    x = point[0]
    self.raw = ("front" if x > 0 else "rear") if abs(x) > .2 else None
    if self.raw is None or self.raw == self.stable:
      self.pending_since = None
    elif self.stable is None:
      self.stable = self.raw
    elif self.pending_since is None:
      self.pending_since = t
    elif t-self.pending_since >= SWITCH_NS:
      self.stable = self.raw
      self.pending_since = None

  def snapshot(self, now, row):
    if (not row or row["state"] not in ("bcw", "follow") or self.last is None
        or self.start != row["start"] or self.last != row["t"] or not 0 <= now-self.last < TTL):
      return None
    return dict(t=self.last, observed=self.raw, stable=self.stable, ready=self.ready,
                pending_ms=None if self.pending_since is None else (self.last-self.pending_since)//MS)
