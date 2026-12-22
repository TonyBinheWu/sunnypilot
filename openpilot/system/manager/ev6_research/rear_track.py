"""EV6 display-only range continuity. Sector number has no calibrated bearing."""
from collections import deque

MS = 1_000_000
TTL = 250 * MS
BCW_TTL = 150 * MS
# Adjacent returns can plateau near closest approach despite fresh 20 Hz scans.
PROGRESS_TTL = 450 * MS
FOLLOW_LIMIT = 1200 * MS


def paired_returns(samples, start_sector=14):
  """One cycle of sectors start_sector.. . Keep both members of each plausible pair."""
  valid = {j: v for j, (v, code, flag) in enumerate(samples, start_sector)
           if 100 <= v <= 1000 and code != 13 and flag == 2}
  return [(v, j) for j, v in valid.items()
          if any(k in valid and abs(valid[k]-v) <= 75 for k in (j-1, j+1))]


class SectorTrack:
  """One provisional return per side. Only simultaneous BCW can start a follow."""
  def __init__(self):
    self.run = deque(maxlen=3)
    self.start = None
    self.confirmed = None
    self.progress = None

  def clear(self):
    self.run.clear()
    self.start = self.confirmed = self.progress = None

  def update(self, t, pairs, bcw):
    if self.run:
      last, distance, sector = self.run[-1]
      dt = t - last
      if dt <= 0:
        return
      if dt >= TTL or (len(self.run) < 3 and dt > 85 * MS):
        self.clear()
      elif dt < 20 * MS:
        return
      else:
        # Prefer the nearest adjacent return inside the current continuity gate.
        # A closer, unrelated sector cannot replace the track on one frame.
        close = [(v, j) for v, j in pairs if -3 <= j-sector <= 7 and abs(v-distance) <= 100]
        if not close:
          return
        raw, slot = min(close)
    if not self.run:
      seeds = [(v, j) for v, j in pairs if j <= 24 and v <= 630]
      if not seeds:
        return
      raw, slot = min(seeds)
      self.start = t
    self.run.append((t, raw, slot))
    if len(self.run) < 3 or t-self.start < 60*MS:
      return
    if bcw is not None and 0 <= t-bcw < BCW_TTL:
      self.confirmed = bcw
      self.progress = t, raw, slot
    elif self.progress is not None:
      stamp, v, j = self.progress
      if t-stamp >= PROGRESS_TTL or t-self.confirmed >= FOLLOW_LIMIT:
        self.confirmed = self.progress = None
      elif slot >= j+2 or abs(raw-v) >= 25:
        self.progress = t, raw, slot

  def snapshot(self, now, bcw):
    if len(self.run) < 3:
      return None
    t, sample_raw, slot = self.run[-1]
    if t-self.start < 60*MS or not 0 <= now-t < TTL:
      return None
    raw = sorted(v for _, v, _ in self.run)[1]
    state = "dot"
    if self.confirmed is not None and now-self.confirmed < FOLLOW_LIMIT and now-self.progress[0] < PROGRESS_TTL:
      state = "bcw" if bcw is not None and 0 <= now-self.confirmed < BCW_TTL else "follow"
    return dict(t=t, start=self.start, slot=slot, raw=raw, sample_raw=sample_raw, state=state,
                bcw_t=self.confirmed if state == "bcw" else None)
