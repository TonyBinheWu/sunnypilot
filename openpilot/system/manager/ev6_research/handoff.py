"""Read-only EV6 event correlations. Never infer object identity from timing."""
from collections import deque

from openpilot.system.manager.ev6_research.decoder import CORNERS, SideEntry, decode
from openpilot.system.manager.ev6_research.left_zone import LeftZone
from openpilot.system.manager.ev6_research.rear_track import MS, SectorTrack, paired_returns

NEAR = {0x272: "L", 0x28a: "R"}  # slots 14..20, provisional side-facing group


class Handoff:
  def __init__(self):
    self.entry = SideEntry()
    self.entry.short_motion = True
    self.bcw = {}
    self.last_bcw = {}
    self.chains = {s: deque(maxlen=10) for s in "LR"}
    self.pending = {}
    self.runs = {s: deque(maxlen=5) for s in "LR"}
    self.last_run = {}
    self.tracks = {s: SectorTrack() for s in "LR"}
    self.left_zone = LeftZone()
    self.groups = {s: {} for s in "LR"}
    self.history = {s: deque(maxlen=48) for s in "LR"}
    self.echo_counts = dict(total=0, lf72=0, rf96=0, lr160=0, rr184=0)
    self.events = deque(maxlen=16)

  def record_scan(self, t, side, group, scan):
    # Pool complete cycles only. The minimum can change reflectors between sectors.
    # Groups 0-6 cover sectors 0-48, including the rear sectors 0-13 so a
    # candidate directly behind can seed before it reaches the side sectors.
    if not 0 <= group <= 6:
      return
    groups = self.groups[side]
    groups[group] = t, scan
    if len(groups) == 7 and t - min(u for u, _ in groups.values()) <= 25 * MS:
      samples = [sample for g in range(7) for sample in groups[g][1]]
      raw, slot = min(((v, j) for j, (v, code, _) in enumerate(samples)
                       if 100 <= v < 8000 and code != 13), default=(8000, -1))
      self.history[side].append((t, slot, raw))
      groups.clear()
      self.record_pairs(t, side, samples)

  @staticmethod
  def link_pair(event, hit):
    t, bcw, trace = hit
    delta = t - event["t"]
    if abs(delta) <= 250 * MS and "pair_ms" not in event:
      event.update(pair_ms=round(delta / MS), pair_bcw=bcw, pair_trace=trace)
      return True
    return False

  def record_pairs(self, t, side, samples):
    chain = self.chains[side]
    pairs = paired_returns(samples, 0)
    self.tracks[side].update(t, pairs, self.bcw.get(side))
    if side == "L":
      self.left_zone.observe(self.tracks[side].snapshot(t, self.bcw.get(side)))
    best = min(pairs, default=None)
    if best is None:
      chain.clear()
      return
    raw, slot = best
    if chain:
      u, j, v = chain[-1]
      if not (0 < t-u <= 85 * MS and 0 <= slot-j <= 7 and abs(raw-v) <= 100):
        chain.clear()
    chain.append((t, slot, raw))
    if len(chain) == 10 and slot - chain[0][1] >= 10:
      stamp = self.last_bcw.get(side)
      active = stamp is not None and 0 <= t-stamp <= 2000 * MS
      hit = t, active, [(j, v) for _, j, v in chain]
      for event in reversed(self.events):
        if event["side"] == side:
          if self.link_pair(event, hit):
            return
          break
      self.pending[side] = hit

  def sweep(self, side, start, end):
    rows = [(t, slot, raw) for t, slot, raw in self.history[side] if start <= t <= end]
    trace = [(round((t-end)/MS), slot, raw) for t, slot, raw in rows]
    # Diagnostic only. Never interpolate a vehicle through a missing cycle.
    if len(rows) < 5 or rows[0][0]-start > 65*MS or end-rows[-1][0] > 65*MS:
      return trace, False
    continuous = all(0 < b-a <= 85*MS and abs(j-i) <= 7 and abs(y-x) <= 100
                     for (a, i, x), (b, j, y) in zip(rows, rows[1:]))
    return trace, continuous and all(0 <= j and x <= 1000 for _, j, x in rows) and rows[-1][1]-rows[0][1] >= 10

  def sector(self, t, side, scan):
    # A short continuous return in the same or neighboring bins, with fresh BCW.
    run = self.runs[side]
    stamp = self.bcw.get(side)
    if stamp is None or not 0 <= t - stamp < 150 * MS:
      run.clear()
      return
    options = [(v, j + 14) for j, (v, code, _) in enumerate(scan) if 100 <= v <= 630 and code != 13]
    if not options:
      run.clear()
      return
    if run:
      u, last, slot = run[-1]
      close = [(v, j) for v, j in options if abs(v - last) <= 70 and abs(j - slot) <= 2]
      if close and 20 * MS <= t - u <= 85 * MS:
        options = sorted(close, key=lambda p: abs(p[0] - last))
      else:
        run.clear()
    v, j = options[0] if run else min(options)
    run.append((t, v, j))
    if len(run) == 5 and t - run[0][0] >= 150 * MS:
      self.last_run[side] = (t, v, j)

  def observe(self, t, bus, address, data):
    if bus == 0 and address == 0x1ba and len(data) == 24:
      flags = next(decode(bus, address, data))
      for side, key in (("L", "left"), ("R", "right")):
        if flags[key] in (1, 2):
          self.bcw[side] = self.last_bcw[side] = t
        else:
          self.bcw.pop(side, None)
          self.runs[side].clear()
    elif bus == 1 and address in CORNERS and len(data) == 32:
      for row in decode(bus, address, data):
        # Local association only. Preserve the DBC ID in the exported event.
        offset = (row["slot"] - 1) * 16
        key = (int.from_bytes(data[offset+5:offset+7], "little") >> 4) & 255
        marker = self.entry.observe(t, dict(row, object_id=key))
        if not marker:
          continue
        side = marker[-1]
        e = dict(t=t, side=side, id8=key, object_id=row["object_id"], entry_x=row["x_m"],
                 entry_y=row["y_m"], vx=row["vx_mps"], prior_ms=None, echo_ms=None)
        run = self.last_run.pop(side, None)
        self.runs[side].clear()
        if run and 0 <= t - run[0] <= 2000 * MS:
          e["sweep"], e["sweep_ok"] = self.sweep(side, run[0], t)
          e.update(prior_ms=round((t-run[0])/MS), range_m=run[1]/100, slot=run[2])
        if side in self.pending:
          self.link_pair(e, self.pending.pop(side))
        track = self.tracks[side]
        # Clear only the advanced side cue when a near-front entry is observed.
        if track.run and track.run[-1][2] >= 28 and 0 <= t-track.run[-1][0] < 150*MS:
          track.clear()
          if side == "L":
            self.left_zone.clear()
        self.events.append(e)
    elif bus == 128 and address == 0x1ea and len(data) == 32:
      # ECAN transmit echo only. Does not prove that the cluster displayed the target.
      bits = int.from_bytes(data, "little")
      # Count raw nonzero triplets separately. Rear positions are provisional.
      self.echo_counts["total"] += 1
      for field, shift in (("lf72", 72), ("rf96", 96), ("lr160", 160), ("rr184", 184)):
        if (bits >> shift) & 7:
          self.echo_counts[field] += 1
      for side, flag, start in (("L", 72, 46), ("R", 96, 75)):
        d = ((bits >> start) & 2047) / 10
        if (bits >> flag) & 7 != 1 or not 0.2 <= d <= 10:
          continue
        for e in reversed(self.events):
          dt = t - e["t"]
          if dt > 500 * MS:
            break
          if dt >= 0 and e["side"] == side:
            predicted = e["entry_x"] + e["vx"] * dt / 1e9
            if e["echo_ms"] is None and abs(d - predicted) <= 1.5:
              e.update(echo_ms=round(dt/MS), front_m=d)
            break

  def recent(self, t):
    return [e for e in self.events if 0 <= t - e["t"] < 2_000 * MS]
