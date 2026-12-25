"""Keeps a vehicle beside us on the screen between the front and the rear sensors. Display only.

Without front corner radars nothing measures the lane beside us from a few metres ahead of the bumper to the reach of the rear corner
radars. A vehicle that was measured on its way into this gap continues with its last speed until the other side sees it, for a short time.
What the camera took it for (scooter, truck) stays with it: the rear radars do not tell. Nothing appears that was not measured before.
"""
from dataclasses import dataclass
from math import exp

from opendbc.car.moving_contacts import MOVING
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA

KINDS = ('car', 'van', 'truck', 'bus', 'motorcycle', 'bicycle')
AREA = (-20., 35.)    # m from the front bumper that are followed
GAP = (-7., 11.)      # m where no sensor may see a vehicle beside us
SIDE = (1.3, 5.5)     # m, the lanes beside ours
LANE = 4.6            # m, further out is mostly the roadside
HOLD = 2.5            # s without a measurement
HOLD_WARNED = 4.0     # s while the car's own blind spot warning is on at that side
LENGTH = 7.           # m that two vehicles in one lane are at least apart
KNOWN = .5            # s it must have been measured
FRONT_CORNERS = 30.   # s after which a car's front corner radars count as missing


@dataclass
class Beside:
  number: int
  kind: str | None
  d: float
  y: float
  raw: float
  raw_at: float
  since: float
  seen: float
  v: float | None = None  # over ground, so that our own braking moves it on the screen as it should


def gather(objects, radar, standing, corners, car):
  """(kind or None, forward from the bumper, right, speed over ground or None), each vehicle once and classified ones first."""
  rows = [(kind, d - RADAR_TO_CAMERA, y, None) for kind, d, y, *_ in objects if kind in KINDS]
  if radar is not None and not any(getattr(radar.radarErrors, k) for k in ('canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary')):
    rows += [(None, lead.dRel, -lead.yRel, lead.vLead) for group in ((radar.leadOne, radar.leadTwo), radar.leadsLeft, radar.leadsRight) for lead in group
             if lead.status and lead.radar and lead.radarTrackId not in standing]
  rows += [(None, d, y, None) for d, y in corners]
  for prefix, sign in (('displayRearLeft', -1), ('displayRearRight', 1)):
    d, y = getattr(car, prefix + 'Distance', 0), getattr(car, prefix + 'Lateral', 0)
    if 0 < d <= 26 and 0 < y <= 13:
      rows.append((None, -d, sign * y, None))
  result = []
  for kind, d, y, v in rows:
    if not (AREA[0] <= d <= AREA[1] and SIDE[0] <= abs(y) <= SIDE[1]):
      continue
    same = next((i for i, other in enumerate(result) if abs(d - other[1]) < 2.5 and abs(y - other[2]) < 1.2), None)
    if same is None:
      result.append((kind, d, y, v))
    elif result[same][3] is None:  # the class from the camera, the speed from the radar
      result[same] = (*result[same][:3], v)
  return result


class SideHandover:
  def __init__(self):
    self.tracks = []
    self.last = None
    self.number = 0
    self.corners_seen = None

  def front_corners(self, tracks, now):
    """A car that measures the lanes beside its bumper needs no help."""
    if tracks is not None and any(str(p.radarSource) in ('corner180', 'corner235') for p in (tracks.displayPoints if tracks.hasDisplayData else tracks.points)):
      self.corners_seen = now
    return self.corners_seen is not None and 0 <= now - self.corners_seen < FRONT_CORNERS

  def update(self, measured, v_ego, warned, now, *, front_corners=False):
    """Rows (kind, forward, right, number, speed, measured) to draw in addition, or in place of a measured row at the same position."""
    dt = 0. if self.last is None else now - self.last
    self.last = now
    if front_corners or not 0 <= dt < .8:
      self.tracks = []
      if front_corners:
        return []
    for t in self.tracks:
      t.d += (t.v - v_ego) * dt if t.v is not None else 0.
    # One sensor sees the end of a vehicle and the other its middle, so a handover needs more room than following does.
    pairs = sorted((abs(t.d - d) + abs(t.y - y), i, j) for i, t in enumerate(self.tracks) for j, (_, d, y, _) in enumerate(measured)
                   if t.y * y > 0 and (abs(t.d - d) < 3. and abs(t.y - y) < 1.4 or now - t.seen > .1 and abs(t.d - d) < 6. and abs(t.y - y) < 2.))
    taken, used, result = {}, set(), []
    for _, i, j in pairs:
      if i not in taken and j not in used:
        taken[i] = j
        used.add(j)
    kept = []
    for i, t in enumerate(self.tracks):
      if i in taken:
        kind, d, y, ground = measured[taken[i]]
        gone = now - t.raw_at
        if abs(d - t.raw) > .005 or gone > .8:  # the camera repeats a position until its next picture
          # Another sensor has another origin: no speed from the step to it.
          if t.seen >= now - .3 and gone > .02:
            speed = v_ego + max(-20., min(20., (d - t.raw) / gone))
            t.v = speed if t.v is None else t.v + (speed - t.v) * (1 - exp(-gone / .5))
          t.d, t.raw, t.raw_at = d, d, now
        t.y, t.seen, t.v = y, now, t.v if ground is None else ground
        t.kind = kind or t.kind
        kept.append(t)
        if kind is None and t.kind is not None and d < 1:
          result.append((t.kind, d, y, t.number, t.v - v_ego if t.v is not None else 0., True))
        continue
      if t.v is None or t.seen - t.since < KNOWN or abs(t.y) > LANE or not GAP[0] <= t.d <= GAP[1]:
        if now - t.seen < .3:
          kept.append(t)
        continue
      rel = t.v - v_ego
      if t.raw > 2 and rel > .3 or t.raw < -1 and rel < -.3 or t.v < (MOVING if v_ego > 1 else -MOVING):
        continue  # it leaves the gap where it came from, is parked or oncoming
      if now - t.seen < (HOLD_WARNED if warned[t.y > 0] else HOLD):
        kept.append(t)
        # No room for it where another vehicle was measured in the same lane: then it is that one, or gone.
        if not any(abs(t.d - d) < LENGTH and abs(t.y - y) < 2. for _, d, y, _ in measured):
          result.append((t.kind or 'car', t.d, t.y, t.number, rel, False))
    for j, (kind, d, y, ground) in enumerate(measured):
      if j not in used:
        self.number = self.number % 9999 + 1
        kept.append(Beside(self.number, kind, d, y, d, now, now, now, ground))
    self.tracks = kept
    return result
