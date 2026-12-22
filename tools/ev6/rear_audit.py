"""Offline only. Run python -m tools.ev6.rear_audit <ordered segments of one drive> > audit.csv"""
import csv
import sys
from bisect import bisect_left, bisect_right

from openpilot.system.manager.ev6_research.handoff import Handoff, MS, NEAR
from openpilot.system.manager.ev6_research.radar_interface import BASES, SIDES, scan_v2

FIELDS = "entry_ns side id8 pair_ms first_slot last_slot first_raw last_raw recent_bcw active_samples active_at_entry last_active_ms front_echo_ms".split()
FIELDS += [f"{src}_{key}" for src in ("cam", "tx") for key in ("frames", "detect_nonzero", "distance_nonzero", "lateral_nonzero")]


def counts(frames, t, side):
  # Companion Carrot DBC 0x1EA. Values include hide states, not evidence of rendering.
  fields = ((160, 7), (139, 255), (152, 63)) if side == "L" else ((184, 7), (163, 255), (172, 63))
  window = frames[bisect_left(frames, (t-2000*MS,)):bisect_right(frames, (t+250*MS, 1 << 256))]
  return [len(window)] + [sum(bool((bits >> shift) & mask) for _, bits in window) if window else None for shift, mask in fields]


def audit(frames):
  h = Handoff()
  events, sources = {}, {2: [], 128: []}
  previous = -1
  activity = {}
  windows = {}
  for t, bus, addr, data in frames:
    if t < previous:
      raise ValueError("Use chronological segments of one drive")
    previous = t
    if addr == 0x1ea and bus in sources and len(data) == 32:
      sources[bus].append((t, int.from_bytes(data, "little")))
    if bus == 1 and addr in SIDES and len(data) == 32:
      side = SIDES[addr]
      samples = scan_v2(data)
      h.record_scan(t, side, addr-BASES[side == "R"], samples)
      chain = h.chains[side]
      if chain and chain[-1][0] == t:
        activity[side, t] = side in h.bcw and t-h.bcw[side] < 150*MS
        if len(chain) == 10 and chain[-1][1]-chain[0][1] >= 10:
          windows[side, tuple((j, v) for _, j, v in chain), t] = sum(activity[side, u] for u, _, _ in chain)
      if addr in NEAR:
        h.sector(t, side, samples)
    else:
      last = h.events[-1] if h.events else None
      h.observe(t, bus, addr, data)
      if h.events and h.events[-1] is not last:
        for e in reversed(h.events):
          if e is last or e["t"] != t:
            break
          side = e["side"]
          active = side in h.bcw and t-h.bcw[side] < 150*MS
          age = round((t-h.last_bcw[side])/MS) if side in h.last_bcw else None
          events.setdefault((t, side, e["id8"]), (e, active, age))
  for (t, side, key), (e, active, age) in sorted(events.items()):
    trace = e.get("pair_trace")
    ends = [*trace[0], *trace[-1]] if trace else [None]*4
    hits = [count for (s, path, u), count in windows.items()
            if trace and s == side and round((u-t)/MS) == e["pair_ms"] and path == tuple(trace)]
    yield [t, side, key, e.get("pair_ms"), ends[0], ends[2], ends[1], ends[3],
           e.get("pair_bcw"), hits[0] if len(hits) == 1 else None, active, age, e["echo_ms"], *counts(sources[2], t, side), *counts(sources[128], t, side)]


if __name__ == "__main__":
  from openpilot.tools.lib.logreader import LogReader
  writer = csv.writer(sys.stdout)
  writer.writerow(FIELDS)
  writer.writerows(audit((e.logMonoTime, f.src, f.address, bytes(f.dat)) for path in sys.argv[1:]
                         for e in LogReader(path) if e.valid and e.which() == "can" for f in e.can))
