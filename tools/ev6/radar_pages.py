"""EV6 display-only radar pages. Coordinates are relative to the front bumper."""
import math
from typing import NamedTuple

from openpilot.system.manager.ev6_research.radar_interface import BASES, read_display, scan_v2
from openpilot.system.manager.ev6_research.rear_track import BCW_TTL, TTL

from openpilot.system.manager.ev6_research.decoder import CORNERS, SideEntry, decode


class RadarPages:
  def __init__(self):
    self.selected = 0
    self.reverse = False
    self.until = 0.0
    self.automatic = False
    self.can_zoom = False

  def update(self, gear, speed, now):
    self.can_zoom = math.isfinite(speed) and abs(speed) <= 10 / 3.6 and gear in ("drive", "reverse")
    if not self.can_zoom:
      self.until = 0.0
      self.selected = 0
    elif self.reverse and gear == "drive":
      self.until = now + 5.0
    if gear == "reverse":
      self.selected = 0
    self.reverse = self.can_zoom and gear == "reverse"
    self.automatic = self.can_zoom and (self.reverse or now < self.until)
    return 1 if self.automatic else self.selected

  def move(self, step):
    if self.can_zoom and not self.automatic:
      self.selected = (self.selected + step) % 2


def radar_rows(radar):
  # The two lists often contain identical objects. Track IDs are local to a source.
  points = {(str(p.radarSource), p.trackId): p for group in (radar.points, getattr(radar, "displayPoints", ())) for p in group}
  return [p for p in points.values() if math.isfinite(p.dRel) and math.isfinite(p.yRel)]


def lead_source(lead):
  if not lead or not lead.present or not math.isfinite(lead.dRel) or lead.dRel <= 0 or not math.isfinite(lead.yRel):
    return None
  if lead.radar:
    return "FUSION" if lead.modelProb > 0.5 else "RADAR"
  return "VISION" if lead.modelProb > 0.5 else None


def arc_points(angle, ratio, wheelbase, width):
  """Approximate rear axle bicycle model. Left-positive steering and lateral position."""
  if not all(math.isfinite(x) for x in (angle, ratio, wheelbase, width)) or ratio < 5 or wheelbase < 1 or width < 1:
    return []
  curvature = math.tan(math.radians(angle / ratio)) / wheelbase
  paths = []
  for side in (-width / 2, width / 2):
    line = []
    for i in range(21):
      s = -i / 4
      a = curvature * s
      dx = math.sin(a) / curvature if abs(curvature) > 1e-6 else s
      dy = (1 - math.cos(a)) / curvature if abs(curvature) > 1e-6 else 0
      line.append((dx - side * math.sin(a), dy + side * math.cos(a)))
    paths.append(line)
  return paths


class SectorCue(NamedTuple):
  range_m: float
  state: str
  zone: str | None = None

  def layout(self, cx, cy, width, sign):
    # Two fixed indicator positions relative to the scan split, not metric vehicle XY.
    high = sign == 1 and self.zone == "front" and self.state != "dot"
    return cx - sign * (width // 4), cy - 16 if high else cy + 19, -23 if high else 11


def sector_cue(row, now):
  if not isinstance(row, dict):
    return ()
  t, raw, state = row.get("t"), row.get("raw"), row.get("state")
  if (type(t) is not int or not 0 <= now-t < TTL or type(raw) is not int or not 100 <= raw <= 1000
      or state not in ("dot", "bcw", "follow")):
    return ()
  stamp = row.get("bcw_t")
  if state == "bcw" and (type(stamp) is not int or not 0 <= now-stamp < BCW_TTL):
    state = "follow"
  scan = row.get("scan_zone")
  zone = None
  # Keep the candidate visible while the left scan is still being acquired.
  # Older snapshots and the right side have no acquisition flag.
  if isinstance(scan, dict) and "ready" in scan and (scan["ready"] is not True or scan.get("t") != t):
    return (SectorCue(raw / 100, "dot"),)
  if (state != "dot" and isinstance(scan, dict) and scan.get("t") == t
      and scan.get("stable") in ("front", "rear")):
    zone = scan["stable"]
  return (SectorCue(raw / 100, state, zone),)


class RearSelector:
  """Display-only continuity per source slot. Slots are not vehicle IDs."""
  def __init__(self):
    self.runs = {}
    self.selected = None
    self.near = []

  def sector(self, t, scan):
    # Side evidence only. V2 bins 14..20 have no calibrated bearing.
    choices = [(v, j) for j, (v, code, _) in enumerate(scan) if 100 <= v <= 630 and code != 13]
    if self.near:
      u, last, slot = self.near[-1]
      if t == u:
        return
      adjacent = [(v, j) for v, j in choices if abs(v-last) <= 70 and abs(j-slot) <= 2]
      if adjacent and 20_000_000 <= t-u <= 100_000_000:
        self.near = self.near[-2:] + [(t, *min(adjacent, key=lambda p: abs(p[0]-last)))]
        return
    self.near = [(t, *min(choices))] if choices else []

  def update(self, points, base):
    for a in range(base, base + 8):
      if a not in points:
        self.runs.pop(a, None)
        continue
      t, (x, y) = points[a]
      run = self.runs.get(a, [])
      if run:
        last, px, py = run[-1]
        if t == last:
          continue
        dt = (t - last) / 1e9
        if not 0 < dt <= .15 or abs(x-px) > .5 + 30*dt or abs(y-py) > .6 + 5*dt:
          run = []
      self.runs[a] = run[-2:] + [(t, x, y)]
    if self.selected not in self.runs or len(self.runs[self.selected]) < 3:
      self.selected = None

  def markers(self, now, active):
    choices = {}
    for a, run in self.runs.items():
      if len(run) != 3 or run[-1][0] - run[0][0] < 60_000_000 or not 0 <= now - run[-1][0] < TTL:
        continue
      # Three-frame median rejects a single outlier without inventing a new track.
      x = sorted(r[1] for r in run)[1]
      y = sorted(r[2] for r in run)[1]
      choices[a] = (math.hypot(x, y), x, y)
    if not choices:
      self.selected = None
      if active and len(self.near) == 3 and 0 <= now - self.near[-1][0] < 150_000_000:
        return ((None, None, True),)
      return ()
    best = min(choices, key=lambda a: choices[a][0])
    if self.selected not in choices or choices[best][0] + 1.5 < choices[self.selected][0]:
      self.selected = best
    _, x, y = choices[self.selected]
    return ((x, y, active),)


class SpasMonitor:
  """Read-only CAN presence check. RX does not imply usable parking information."""
  sizes = {0x165: 24, 0x16A: 32}

  def __init__(self):
    self.last_seen = {}
    self.probe_seen = {}
    self.entry = SideEntry()
    self.mark = None
    self.xy_test = {}
    self.tracked = {}
    self.rear = [RearSelector() for _ in BASES]
    self.bcw = None
    self.scan_minima = {}

  # Unidentified Bus 1 traffic. A fresh ID is not a detected object.
  groups = (range(0x1b6, 0x1ba), (0x1fb,), range(0x2bb, 0x2bf))
  probes = frozenset().union(*groups)

  def ranges(self, now_ns):
    # Each side pools 56 sectors, not necessarily rear-facing or linked to a V1 dot.
    return tuple(min((v for a, (t, v) in self.scan_minima.items()
                      if base <= a < base + 8 and 0 <= now_ns - t < TTL), default=None) for base in BASES)

  def samples(self, now_ns):
    recent = self.mark[1] if self.mark and 0 <= now_ns - self.mark[0] < 2_000_000_000 else ""
    return tuple(sum(addr in self.probe_seen and 0 <= now_ns - self.probe_seen[addr] < 250_000_000
                     for addr in group) for group in self.groups) + (recent,) + self.ranges(now_ns) + self.rear_markers(now_ns)

  def observe_xy(self, payload):
    self.xy_test, self.scan_minima, self.tracked = read_display(payload)
    if self.tracked is not None:
      return
    for selector, base in zip(self.rear, BASES, strict=True):
      selector.update(self.xy_test, base)

  def test_points(self, now_ns):
    return tuple(tuple(point for a, (t, point) in sorted(self.xy_test.items())
                       if base <= a < base + 8 and 0 <= now_ns - t < TTL) for base in BASES)

  def rear_markers(self, now_ns):
    # The live tracker owns both sides, including explicitly empty results.
    # Only legacy snapshots fall through to the old XY experiment.
    if self.tracked is not None:
      return tuple(sector_cue(self.tracked.get(side), now_ns) for side in "LR")
    # BCW changes the symbol on its side only. Only stable V2 plus BCW can supply a side-only marker.
    active = self.bcw[1:] if self.bcw and 0 <= now_ns - self.bcw[0] < 150_000_000 else (False, False)
    return tuple(selector.markers(now_ns, active[i]) for i, selector in enumerate(self.rear))

  def observe(self, event):
    if event.valid:
      for frame in event.can:
        address = frame.address
        if address == 0x1ba and frame.src == 0:
          self.bcw = None
          if len(frame.dat) == 24:
            flags = next(decode(0, address, frame.dat))
            self.bcw = event.logMonoTime, flags["left"] in (1, 2), flags["right"] in (1, 2)
        if self.tracked is None and address in (0x272, 0x28a) and frame.src == 1 and len(frame.dat) == 32:
          self.rear[int(address == 0x28a)].sector(event.logMonoTime, scan_v2(frame.dat))
        if address in CORNERS and frame.src == 1:
          for row in decode(1, address, frame.dat):
            marker = self.entry.observe(event.logMonoTime, row)
            if marker:
              self.mark = event.logMonoTime, marker[-1]
        if address in self.probes and frame.src == 1 and len(frame.dat) == 32:
          self.probe_seen[address] = event.logMonoTime
        if address in self.sizes and frame.src < 128 and len(frame.dat) == self.sizes[address]:
          self.last_seen[address] = event.logMonoTime

  def label(self, now_ns):
    def status(address):
      age = now_ns - self.last_seen.get(address, -1_000_000_000)
      return "RX" if 0 <= age < 1_000_000_000 else "--"

    return f"SPAS   165 {status(0x165)}    16A {status(0x16A)}"


def road_segments(model, camera_to_bumper, limit=80, bev=False):
  """Clip model polylines to the radar view. Radar lateral coordinates are left-positive."""
  curves = [] if bev else [(model.position, True)]
  if bev:
    curves.extend((edge, True) for edge in model.roadEdges)
  curves.extend((lane, False) for lane, prob in zip(model.laneLines, model.laneLineProbs, strict=False) if prob >= 0.5)
  for curve, is_path in curves:
    previous = None
    for x, y in zip(curve.x, curve.y, strict=False):
      if not (math.isfinite(x) and math.isfinite(y)):
        previous = None
        continue
      point = (x - camera_to_bumper, -y)
      if previous is not None:
        d, lat = previous
        dx, dy = point[0] - d, point[1] - lat
        if dx > 0:
          lo, hi = max(0.0, -d / dx), min(1.0, (limit - d) / dx)
          # Leave a small margin for the stroke so curves cannot spill into the camera.
          if dy:
            a, b = (-8.4 - lat) / dy, (8.4 - lat) / dy
            lo, hi = max(lo, min(a, b)), min(hi, max(a, b))
          elif abs(lat) > 8.4:
            hi = 0
          if lo < hi:
            yield is_path, (d + dx * lo, lat + dy * lo), (d + dx * hi, lat + dy * hi)
      previous = point


# Side tracks near the bumper only. Never extrapolate past zero.
def side_speed(points, sign):
  side = [p for p in points if str(p.radarSource) == "corner180" and 0 <= p.dRel <= 0.2
          and 1.4 <= sign * p.yRel <= 4.5 and math.isfinite(p.vRel)]
  return f"{min(side, key=lambda p: abs(p.yRel)).vRel:+.1f}" if side else "--"


class BevMap:
  """Local panel coordinates. Keep icons outside the header, labels and footer."""
  def __init__(self, w, h):
    self.cx = w // 2
    self.sy = (h - 42) / 155
    self.cy = 25 + round(95 * self.sy)
    self.sx = (self.cx - 10) / 9

  def xy(self, d, lat):
    # Keep the central lanes wide, compress the periphery without stacking dots at the edge.
    offset = min(abs(lat), 6) * self.sx
    offset += max(0, abs(lat) - 6) * (self.cx - 10 - 6 * self.sx) / 19
    return self.cx - round(math.copysign(offset, lat)), self.cy - round(d * self.sy)


def passing_side(points, entry):
  """Corroborate recent side entry with a measured, advancing corner track."""
  if entry not in ("L", "R"):
    return None
  sign = 1 if entry == "L" else -1
  for p in points:
    if (str(p.radarSource) == "corner180" and p.measured and p.trackId >= 1000
        and 0.2 < p.dRel <= 12 and 1.4 <= sign * p.yRel <= 4.5 and 0.5 < p.vRel <= 45):
      return entry
  return None
