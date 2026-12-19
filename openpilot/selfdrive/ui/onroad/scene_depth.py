"""Display-only reconstruction from the ROAD first-surface distribution. No actuator or cluster consumers."""
from dataclasses import dataclass
import math

import numpy as np

POINT_LIMIT, BAND_LIMIT = 96, 24


@dataclass(frozen=True)
class Surface:
  frame: int = -1
  boot_eof: int = 0
  cells: tuple = ()
  points: tuple = ()
  bands: tuple = ()
  expires: float = 0.
  motion: tuple | None = None
  stamp: float = 0.

  def display(self, now):
    # Model the short ego arc only. Dynamic agents never become static landmarks.
    if now >= self.expires:
      return Surface()
    if self.motion is None:
      return self if self.frame < 0 or now-self.stamp < .15 else Surface()
    speed, rate = self.motion
    age = now-self.stamp
    distance, turn = speed*age, rate*age
    if age < 0 or distance > 4 or abs(turn) > .2:
      return Surface()
    c, s = math.cos(turn), math.sin(turn)
    dx = -distance*s/turn if turn else -distance
    dy = distance*(1-c)/turn if turn else 0.

    def move(x, y, z):
      return x*c+y*s+dx, y*c-x*s+dy, z

    def visible(points):
      return tuple(p for row in points if (p := move(*row))[0] >= 2)

    bands = tuple((*start, *move(*row[3:])) for row in self.bands if (start := move(*row[:3]))[0] >= 2)
    return Surface(self.frame, self.boot_eof, visible(self.cells), visible(self.points), bands, self.expires)


def reconstruct(occupied, visible_free, inverse, height, roi):
  """One bounded pass over the existing optical-Z bins. Do not average across depth edges."""
  if occupied.shape != (1, 43, 36, 64) or visible_free.shape != occupied.shape:
    raise ValueError('Unexpected occupancy output dimensions')
  grid, free = occupied[0], visible_free[0]
  # Keep reductions on contiguous planes. Avoid transposing all 43 planes for argmax.
  confidence = grid.max(0)
  valid = ((grid.min(0) >= 0) & (confidence <= 1) & (free.min(0) >= 0) & (free.max(0) <= 1))
  x0, y0, x1, y1 = roi

  def project(row, col, depth):
    pixels = np.array([x0+(col+.5)*(x1-x0)/64, y0+(row+.5)*(y1-y0)/36, np.ones_like(depth)])
    x, y, down = (inverse @ pixels) * depth
    z = height - down
    return np.column_stack([x, y, z]), (x >= 2) & (x <= 45) & (np.abs(y) <= 17) & (z >= -.65) & (z <= 6)

  row, col = np.nonzero(valid & (confidence >= .22))
  depth = grid[:, row, col].argmax(0) + 2.5
  xyz, inside = project(row, col, depth)
  xyz = xyz[inside]
  raised = xyz[xyz[:, 2] >= .5]
  cells = []
  if len(raised):
    # One sortable integer per metre cell, including the signed lateral axis.
    x, y, z = np.floor(raised + [0, 0, .5]).astype(np.int32).T
    keys = np.unique(((x*36 + y+17)*8) + z)[:96]
    cells = np.column_stack([keys//288+.5, (keys//8)%36-16.5, keys%8]).tolist()
  # The point layer preserves distinct rays even when many hit the same metre cell.
  sample = np.linspace(0, len(xyz)-1, min(len(xyz), POINT_LIMIT), dtype=int)
  points = xyz[sample].round(3).tolist()

  # Only show an interval for a diffuse, bracketed return. Never feed it to distance fusion.
  row, col = np.nonzero((valid & (confidence >= .065) & (confidence < .22) & (free[0] >= .75))[2::4, 2::4])
  row, col = row*4+2, col*4+2
  if not len(row):
    return cells, points, []
  remaining = free[:, row, col]
  first, last = (remaining <= .75).argmax(0), (remaining <= .25).argmax(0)
  start, a = project(row, col, first+2)
  end, b = project(row, col, last+3)
  mode, c = project(row, col, grid[:, row, col].argmax(0)+2.5)
  ok = a & b & c & (mode[:, 2] >= .5) & (remaining.min(0) <= .25) & (last >= first) & (last-first < 8)
  bands = np.column_stack([start, end])[ok][:BAND_LIMIT].round(3).tolist()
  return cells, points, bands


def paired_hint(road, wide, primary, secondary):
  """Same C4 exposure window, two calibrated ground contacts. No assumed stereo baseline."""
  if (getattr(road, 'size', None) != (1344, 760) or getattr(wide, 'size', None) != road.size
      or road.name != 'road' or wide.name != 'wide' or not road.calibration or not wide.calibration
      or len(road.calibration) != 4 or len(wide.calibration) != 7 or primary[0] != secondary[0]):
    return None
  if (abs(road.calibration[-1]-wide.calibration[-1]) > .025 or
      any(abs(a-b) > .004 for a, b in zip(road.calibration[:3], wide.calibration[:3], strict=True))):
    return None
  dt = abs(road.boot_eof-wide.boot_eof)*1e-9
  if dt > .020 or not road.ego or not wide.ego:
    return None
  if not all(math.isfinite(v) and math.isfinite(w) and abs(v)*dt <= .18 and abs(w)*dt <= .005 for v, w in (road.ego, wide.ego)):
    return None
  _, x, y, _ = primary
  _, u, v, _ = secondary
  if 3 <= x <= 35 and abs(x-u) <= min(1., .08*x) and abs(y-v) <= .4:
    return [round(u, 3), round(v, 3)]
  return None


def refine_display(objects, packet, surface):
  """Bounded correction of unambiguous matched detections, never image-only classes or radar measurements."""
  if not surface or not surface.points or surface.frame < 0 or len(objects) != len(packet['objects']):
    return objects
  sources = packet.get('sources', {})
  if sources.get('road') != [surface.frame, surface.boot_eof] or 'wide' not in sources:
    return objects
  result = list(objects)
  for index, u, v in packet.get('depthPairs', ())[:24]:
    if type(index) is not int or not 0 <= index < len(objects):
      continue
    kind, x, y, heading = objects[index]
    if not (3 <= x <= 35 and abs(u-x) <= min(1., .08*x) and abs(v-y) <= .4):
      continue
    if any(j != index and abs(x-a) < 2 and abs(y-b) < 1.2 for j, (_, a, b, _) in enumerate(objects)):
      continue
    hits = [a for a, b, z in surface.points if .5 <= z <= 2.5 and abs(a-x) <= .85 and abs(b-y) <= .48]
    if not hits:
      # Three observed ground rays may confirm the two contact estimates. Their
      # range is never treated as object depth, nor used to raise a new voxel.
      if any(z >= .5 and abs(a-x) < 2 and abs(b-y) < .8 for a, b, z in surface.points):
        continue
      contacts = [b for a, b, z in surface.points if abs(z) <= .22 and abs(a-x) <= .6 and abs(a-u) <= .6
                  and abs(b-y) <= .48 and abs(b-v) <= .48]
      if len(contacts) >= 3 and min(contacts) <= y <= max(contacts) and max(contacts)-min(contacts) >= .15:
        result[index] = kind, .8*x + .2*u, .8*y + .2*v, heading
      continue
    if len(hits) < 3 or max(hits)-min(hits) > .65:
      continue
    depth = sorted(hits)[len(hits)//2]
    if abs(depth-u) <= .65:
      # ROAD carries the largest weight. Keep the original bearing for the depth contribution.
      d = .6*x + .2*u + .2*depth
      result[index] = kind, d, .6*y + .2*v + .2*y*depth/x, heading
  return result
