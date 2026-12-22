"""Passive left-only comparison. Run with ordered rlogs from a single drive."""
from bisect import bisect_left
from collections import defaultdict
import csv
import sys

from openpilot.system.manager.ev6_research.decoder import CORNERS, decode
from openpilot.system.manager.ev6_research.handoff import Handoff
from openpilot.system.manager.ev6_research.radar_interface import scan_v2
from openpilot.system.manager.ev6_research.rear_track import MS, TTL
from openpilot.system.manager.ev6_research.sector_geometry import project_sector

FIELDS = "entry_ns id8 status scan_ns state slot dt_ms scan_x scan_y front_x front_y dx dy dy_plus_091 time_gate".split()
ZONE_FIELDS = "start t state slot sample_raw scan_x scan_y observed stable pending_ms ready".split()
MAX_SKEW_NS = 15 * MS


def compare(entry, samples, front, confirmed):
  """One row per entry. Never turn zero/near-zero front X into a distance reference."""
  t, key = entry
  result = dict(entry_ns=t, id8=key, status="unpaired")
  if not samples or not front:
    return result
  # The latest run must still be fresh at entry. Do not fall back to a different run.
  end = bisect_left(samples, (t,))
  if not end or t-samples[end-1][0] >= TTL:
    return result
  start = samples[end-1][1]
  if start not in confirmed or confirmed[start] >= t:
    return result
  for i in range(end-1, -1, -1):
    u, run, state, slot, raw, ready = samples[i]
    if run != start or u < confirmed[start] or t-u > 600*MS:
      break
    k = bisect_left(front, (u,))
    nearby = [p for p in front[max(0, k-1):k+1] if p[0] <= t]
    if not nearby:
      continue
    v, fx, fy = min(nearby, key=lambda p: abs(p[0]-u))
    if abs(v-u) > 40*MS:
      continue
    x, y = project_sector("L", slot, raw)
    status = "near_zero" if fx <= .2 else "dot_only" if state == "dot" else "overlap"
    result.update(status=status, scan_ns=u, state=state, slot=slot, dt_ms=round((v-u)/MS, 3),
                  scan_x=round(x, 3), scan_y=round(y, 3), front_x=fx, front_y=fy)
    if fx > .2:
      result.update(dx=round(x-fx, 3), dy=round(y-fy, 3), dy_plus_091=round(y+.91-fy, 3))
    if status == "overlap":
      result["time_gate"] = "short_track" if not ready else "wide_skew" if abs(v-u) > MAX_SKEW_NS else "pass"
    break
  return result


def review(frames):
  h = Handoff()
  samples, timeline = [], []
  entries = {}
  front = defaultdict(list)
  confirmed = {}
  previous = -1
  for t, bus, addr, data in frames:
    if t < previous:
      raise ValueError("Use one drive in timestamp order")
    previous = t
    if bus == 1 and 0x270 <= addr <= 0x276 and len(data) == 32:
      h.record_scan(t, "L", addr-0x270, scan_v2(data))
      row = h.tracks["L"].snapshot(t, h.bcw.get("L"))
      if not row or row["t"] != t or (samples and samples[-1][0] == t):
        continue
      if row["state"] == "bcw":
        confirmed.setdefault(row["start"], t)
      zone = h.left_zone.snapshot(t, row)
      samples.append((t, row["start"], row["state"], row["slot"], row["sample_raw"], bool(zone and zone["ready"])))
      if zone:
        x, y = project_sector("L", row["slot"], row["sample_raw"])
        timeline.append(dict(start=row["start"], state=row["state"], slot=row["slot"], sample_raw=row["sample_raw"],
                             scan_x=round(x, 3), scan_y=round(y, 3), **zone))
    elif bus == 0 and addr == 0x1ba:
      h.observe(t, bus, addr, data)
    elif bus == 1 and addr in CORNERS and len(data) == 32:
      h.observe(t, bus, addr, data)
      for r in decode(bus, addr, data):
        if r["quality"] and r["y_m"] > 0:
          key = (int.from_bytes(data, "little") >> (44+(r["slot"]-1)*128)) & 255
          front[key].append((t, r["x_m"], r["y_m"]))
      for event in reversed(h.events):
        if event["t"] != t:
          break
        if event["side"] == "L":
          entries[t, event["id8"]] = None
  return [compare(e, samples, front[e[1]], confirmed) for e in entries], timeline


if __name__ == "__main__":
  from openpilot.tools.lib.logreader import LogReader
  arguments = sys.argv[1:]
  zones = "--zones" in arguments
  paths = [arg for arg in arguments if arg != "--zones"]
  if not paths:
    raise SystemExit("python -m tools.ev6.left_review [--zones] <ordered rlogs>")
  comparisons, timeline = review((e.logMonoTime, f.src, f.address, bytes(f.dat))
                                 for path in paths for e in LogReader(path) if e.valid and e.which() == "can" for f in e.can)
  writer = csv.DictWriter(sys.stdout, ZONE_FIELDS if zones else FIELDS)
  writer.writeheader()
  writer.writerows(timeline if zones else comparisons)
