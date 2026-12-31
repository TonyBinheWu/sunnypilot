"""Which way the vehicles around us point, from the way they have driven. Display only.

The radars report positions, not directions. They are kept on the ground by adding up our own driving, so a car that waits keeps its
direction while we turn. Until a vehicle has driven a few metres it follows the road: the planned path ahead, our own way behind.
"""
from collections import deque
from math import atan2, cos, exp, hypot, isfinite, pi, radians, remainder, sin, sqrt

import numpy as np

from opendbc.car.moving_contacts import turn_rate
from openpilot.selfdrive.ui.driving_intent import CLIPPED_CORNER_MAX_M

WAY = 3.0             # m a vehicle has to drive before its own way counts, more when it is far away
WAY_FRACTION = .08
SPAN = .6             # s of its way that count at least
ROUGH = .35           # m the way may scatter to the sides
FORGET = 1.0          # s
CALM = radians(10)    # smaller angles to the road are mostly noise and are shown reduced
SETTLE, SLOW = .25, .8  # s, with and without an own way
AXLE = 5.2            # m from our front bumper, where the radar is, back to the middle of our turn
AGAINST, ALONG = -2.5, .5  # m/s along the road at which a vehicle comes towards us, and no longer does
DIFFER, DIFFER_PART = 2., .3  # m/s and share by which its way and the speed the radar measures may differ
FLIP = radians(75)    # no vehicle turns this far at once: the direction was a mistake and is not turned but replaced
PLAN = 25.            # m the planned path has to be long
TRAIL = 70            # places of our own way, one per metre


def wrap(angle):
  return remainder(angle, 2 * pi)


def radar_targets(data):
  """(key, forward, right, speed) of every measured radar return."""
  if data is None or any(getattr(data.errors, name) for name in ('canError', 'wrongConfig', 'radarFault', 'radarUnavailableTemporary')):
    return []
  rows = []
  for p in data.displayPoints if data.hasDisplayData else data.points:
    source = str(p.radarSource)
    if (p.measured and (source == 'frontRadar' or source.startswith('corner')) and -62 <= p.dRel <= 110 and abs(p.yRel) <= 18
        and isfinite(p.vLead) and not (source in ('corner180', 'corner235') and 0 <= p.dRel <= CLIPPED_CORNER_MAX_M)):
      rows.append(((source, p.trackId), p.dRel, -p.yRel, p.vLead))
  return rows


def told_headings(data):
  """{key: rad to the left of our direction} of what the corner radars themselves have seen driving."""
  if data is None:
    return {}
  return {(str(p.radarSource), p.trackId): p.heading for p in (data.displayPoints if data.hasDisplayData else data.points)
          if p.measured and str(p.radarSource) == 'corner430' and str(getattr(p, 'motion', '')) in ('ahead', 'oncoming', 'crossing')}


class Headings:
  def __init__(self):
    self.reset()

  def reset(self):
    self.x = self.y = self.yaw = 0.  # our place on the ground, y and yaw to the left
    self.last = None
    self.speed = self.turn = 0.
    self.trail = deque(maxlen=TRAIL)
    self.tracks = {}
    self.rows = ()  # (forward, right, angle to the right, key) of what has an angle

  def update(self, targets, v_ego, steering_deg, now, path=None, told=None):
    """path: forward and right arrays of the planned path. told: told_headings()."""
    if not (isfinite(v_ego) and isfinite(steering_deg)):
      return
    turn = turn_rate(v_ego, steering_deg)
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < .8:
      self.reset()
      dt = 0.
    speed, rate = (v_ego + self.speed) / 2, (turn + self.turn) / 2
    if self.last is None:
      speed, rate = v_ego, turn
    self.last, self.speed, self.turn = now, v_ego, turn
    middle = self.yaw + rate * dt / 2
    self.x += speed * dt * cos(middle)
    self.y += speed * dt * sin(middle)
    self.yaw += rate * dt
    if not self.trail or hypot(self.x - self.trail[-1][0], self.y - self.trail[-1][1]) > 1:
      self.trail.append((self.x, self.y, self.yaw))
    self.tracks = {key: track for key, track in self.tracks.items() if now - track['way'][-1][0] < FORGET}
    plan = None
    if path is not None and len(path[0]) > 2 and len(path[0]) == len(path[1]) and path[0][-1] > PLAN:
      plan = np.asarray(path[0], dtype=float), np.asarray(path[1], dtype=float)

    s, c, rows = sin(self.yaw), cos(self.yaw), []
    for key, d, right, v in targets:
      f, left = d + AXLE, -right
      x, y = self.x + f * c - left * s, self.y + f * s + left * c
      track = self.tracks.get(key)
      if track is None:
        track = self.tracks[key] = {'way': deque(maxlen=64), 'yaw': None, 'shown': None, 'against': False}
      way = track['way']
      if way:
        gone = now - way[-1][0]
        if gone <= 0:
          continue
        if hypot(x - way[-1][1], y - way[-1][2]) > 1.2 + 1.5 * abs(v) * gone + 2 * gone:
          way.clear()  # the number belongs to another object now, or to another spot on it
          track['yaw'] = track['shown'] = None
          track['against'] = False
      way.append((now, x, y))
      # The radar measures at once whether it comes towards us, its way tells only after some metres
      track['against'] = v < AGAINST or (track['against'] and v < ALONG)
      measured = self._direction(way, now, max(WAY, WAY_FRACTION * abs(d)))
      if told and key in told:
        track['yaw'] = self.yaw + told[key]
      elif measured is not None and self._agrees(way, measured, v):
        track['yaw'] = measured
      road = self._road(d, right, x, y, plan)
      if track['against']:
        road = (self.yaw if road is None else road) + pi
      yaw = road
      if track['yaw'] is not None:
        base = self.yaw if road is None else road
        off = wrap(track['yaw'] - base)
        yaw = base + off * min(abs(off) / CALM, 1.)
      if yaw is None:
        continue
      if track['shown'] is None:
        track['shown'] = yaw
      settle = SLOW if track['yaw'] is None else SETTLE
      off = wrap(yaw - track['shown'])
      track['shown'] += off if abs(off) > FLIP else off * (1 - exp(-dt / settle))
      rows.append((d, right, -wrap(track['shown'] - self.yaw), key, track['yaw'] is not None))
    # Returns with an own way first, the others only follow the road
    self.rows = tuple(row[:4] for row in sorted(rows, key=lambda row: not row[4]))

  def _agrees(self, way, yaw, v):
    """Whether its way fits the speed along our road that the radar measured. The number of a return can move on to another vehicle."""
    start = way[0]
    seconds = way[-1][0] - start[0]
    along = hypot(way[-1][1] - start[1], way[-1][2] - start[2]) / max(seconds, .05) * cos(yaw - self.yaw)
    return abs(along - v) <= DIFFER + DIFFER_PART * abs(v)

  @staticmethod
  def _direction(way, now, needed):
    """Direction of the last few metres. None when it has not driven that far, or jumps about."""
    _, x, y = way[-1]
    start = next((i for i in range(len(way) - 1, -1, -1) if now - way[i][0] >= SPAN and hypot(x - way[i][1], y - way[i][2]) >= needed), None)
    if start is None or len(way) - start < 3:
      return None
    first = way[start]
    for _ in range(start):
      way.popleft()
    points = np.array(way)[:, 1:]
    points = points - points.mean(axis=0)
    _, size, axes = np.linalg.svd(points, full_matrices=False)
    if size[1] > ROUGH * sqrt(len(points)):
      return None
    dx, dy = axes[0]
    if dx * (x - first[1]) + dy * (y - first[2]) < 0:
      dx, dy = -dx, -dy
    return atan2(dy, dx)

  def _road(self, d, right, x, y, plan):
    if d < -2:
      gap, yaw = min((hypot(x - a, y - b), yaw) for a, b, yaw in self.trail)
      return yaw if gap < 6 else None
    if plan is not None and 0 < d < plan[0][-1] - 3:
      a, b, c = np.interp((max(d - 3, 0), d, d + 3), *plan)
      angle = atan2(c - a, d + 3 - max(d - 3, 0))
      if abs(angle) < radians(50) and abs(right - b) < 6:
        return self.yaw - angle
    return None

  def at(self, forward, right):
    """Angle to the right of the vehicle at this place, None when unknown."""
    best = min(((hypot(d - forward, 1.5 * (y - right)), i) for i, (d, y, _, _) in enumerate(self.rows)
                if abs(d - forward) < 2 and abs(y - right) < 1.2), default=None)
    return None if best is None else self.rows[best[1]][2]
