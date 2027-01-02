"""Where the car is on the prepared map, and the tunnel around or ahead of it. Display only.

Without the drawing library, so that the web server can use it as well. It does not depend on whether the map is drawn.
"""
import json
import math
from math import inf
from pathlib import Path

import numpy as np

from openpilot.selfdrive.navigation.scene_pose import snapshot
from openpilot.selfdrive.navigation.scene_world import DEGREE


def turn(angle):
  return math.atan2(math.sin(angle), math.cos(angle))


class Pose:
  """Moves with the car between fixes and eases onto each new one."""
  def __init__(self):
    self.view = None   # lat, lon, heading
    self.at = 0.0
    self.estimated = False   # without a fix at the moment

  @staticmethod
  def _ahead(view, distance, heading, turned=0.0):
    middle = heading + turned / 2
    return (view[0] + math.cos(middle) * distance / DEGREE,
            view[1] + math.sin(middle) * distance / (DEGREE * math.cos(math.radians(view[0]))), heading + turned)

  def step(self, pose, now):
    fix = snapshot(pose, now)
    self.estimated = fix is not None and fix['estimated']
    if fix is None:
      self.view = None
      return None
    want = self._ahead((fix['lat'], fix['lon']), fix['speed'] * fix['age'], fix['heading'])
    dt, self.at = min(max(now - self.at, 0.0), .2), now
    if self.view is not None:
      moved = self._ahead(self.view, fix['speed'] * dt, self.view[2], fix['yawRate'] * dt)
      north, east = (want[0] - moved[0]) * DEGREE, (want[1] - moved[1]) * DEGREE * math.cos(math.radians(want[0]))
      if math.hypot(north, east) <= 15:
        k = 1 - math.exp(-dt / .5)
        self.view = (moved[0] + (want[0] - moved[0]) * k, moved[1] + (want[1] - moved[1]) * k,
                     moved[2] + turn(want[2] - moved[2]) * (1 - math.exp(-dt / .35)))
        return self.view
    self.view = want
    return want


def outer_lanes(model):
  """Leftmost and rightmost lane line just ahead, metres to the right."""
  near = [float(np.interp(8., line.x, line.y)) for line, prob in zip(model.laneLines, model.laneLineProbs, strict=False) if prob >= .5 and len(line.x) > 1]
  return (min(near), max(near)) if len(near) > 1 else None


WIDE, RIGHT = 4., 1.5  # m: half width of a road with painted halves, and how far right of its middle the car is at least


def road_shift(ends, half, lanes=None, way=None):
  """Smallest sideways move that puts the car inside the nearest road running its way. ends: (n, 2, 2) forward / right
  way: 1 or -1 where one may only drive along or against them, 0 for both, where we keep to the right half."""
  a, b = ends[:, 0], ends[:, 1]
  along = b[:, 0] - a[:, 0]
  use = ((a[:, 0] <= 0) != (b[:, 0] <= 0)) & (np.abs(along) >= .93 * np.hypot(along, b[:, 1] - a[:, 1]))
  way = np.full(len(ends), np.nan) if way is None else way
  use &= ~(way * along < 0)  # never the other carriageway
  if not use.any():
    return 0.0
  way = way[use]
  a, b, half, along = a[use], b[use], half[use], along[use]
  y = a[:, 1] - (b[:, 1] - a[:, 1]) * a[:, 0] / along
  room = np.maximum(half - 1.33, 0)
  low, high = -room, np.where(way == 0, np.where(half >= WIDE, -np.minimum(RIGHT, room), 0.), room)
  top = high
  if lanes is not None:
    low, high = np.maximum(low, lanes[1] - half), np.minimum(high, lanes[0] + half)
    middle = np.clip((low + high) / 2, -room, top)
    low, high = np.where(low > high, middle, low), np.where(low > high, middle, high)
  move = np.clip(y, low, high) - y
  best = float(move[np.argmin(np.abs(move))])
  return best if abs(best) < 12 else 0.0


def locate(ends, facts, roads, model):
  """(start, end, sure) of the tunnel around or ahead of the car in m, or None.

  ends: (n, 2, 2) forward / right, facts: half width, number and open ends of each piece, roads: open roads like ends.
  Not sure when an open road runs on beside the tunnel: the car may take that one.
  """
  ahead = None
  for number in np.unique(facts[:, 1]):
    use = facts[:, 1] == number
    half, flags = float(facts[use, 0].max()), int(facts[use, 2][0])
    line = np.vstack((ends[use][:, 0], ends[use][-1:, 1]))
    for points, opened in ((line, (flags & 1, flags & 2)), (line[::-1], (flags & 2, flags & 1))):
      step = np.diff(points, axis=0)
      length = np.maximum(np.hypot(step[:, 0], step[:, 1]), 1e-3)
      at = np.r_[0., np.cumsum(length)]
      along = -np.sum(points[:-1] * step, axis=1) / length
      place = np.clip(along, 0, length)
      nearest = points[:-1] + step * (place / length)[:, None]
      i = int(np.argmin(np.hypot(nearest[:, 0], nearest[:, 1])))
      driven = float(at[i] + along[i])
      hit = None
      if np.hypot(*nearest[i]) < half + 7 and step[i, 0] > .8 * length[i] and 0 <= driven <= at[-1]:
        hit = (-inf if opened[0] else -driven, inf if opened[1] else float(at[-1]) - driven)
        beside = nearest[i]
      elif not opened[0] and 0 < points[0, 0] < 140:
        z, x = points[0]
        path, bend = 0., 0.
        if model is not None and len(model.position.x) > 1:
          path, before = np.interp((z, max(z - 8, 0)), model.position.x, model.position.y)
          bend = (path - before) / 8 if z >= 8 else 0.
        aligned = (step[0, 0] + bend * step[0, 1]) / (length[0] * np.hypot(1, bend))
        if abs(x - path) < half + 3 and aligned > .8:
          hit = (float(z), inf if opened[1] else float(z + at[-1]))
          k = min(int(np.searchsorted(at, 25.)), len(points) - 1)
          beside = points[k]
      if hit is None or ahead is not None and (ahead[0], -ahead[1]) <= (hit[0], -hit[1]):
        continue
      sure = True
      if len(roads):
        a, d = roads[:, 0] - beside, roads[:, 1] - roads[:, 0]
        size = np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-3)
        t = np.clip(-np.sum(a * d, axis=1) / size ** 2, 0, 1)
        gap = np.hypot(*(a + d * t[:, None]).T)
        sure = not ((gap < 14) & (np.abs(d[:, 0]) > .8 * size)).any()
      ahead = (*hit, sure)
  return ahead


class MapPlace:
  NAMES = ('origin', 'lines', 'tunnels')  # what it reads of the map, None for everything

  def __init__(self, world=None, pose=None):
    if world is None or pose is None:
      from openpilot.selfdrive.navigation import sceneworldd
      world, pose = world or sceneworldd.WORLD, pose or sceneworldd.POSE
    self.world_path, self.pose_path = Path(world), Path(pose)
    self.motion = Pose()
    self.reset()

  def reset(self):
    self.tunnel = None       # the tunnel ahead of or around the car
    self.located = False     # there is a place on the map to judge that
    self.pose = self.world = self.stamp = None
    self.next_read = self.next_shape = 0.0
    self.shift = self.shift_at = 0.0
    self.motion.view = None

  def _read(self, now):
    self.next_read = now + .1
    try:
      self.pose = json.loads(self.pose_path.read_bytes())
      stamp = self.world_path.stat().st_mtime_ns
      if stamp != self.stamp:
        with np.load(self.world_path, allow_pickle=False) as data:
          world = {name: data[name] for name in (self.NAMES or data.files) if name in data.files}
        self.world, self.stamp = world, stamp
    except (OSError, ValueError, KeyError, EOFError):
      self.pose = None

  def find(self, now, model, period=.05):
    """Only the tunnel, for a view that does not draw the map."""
    if now >= self.next_read:
      self._read(now)
    if now < self.next_shape:
      return
    self.next_shape = now + period
    self.tunnel, self.located = None, False
    try:
      view = self.motion.step(self.pose, now)
      if view is not None and self.world is not None:
        self._place(now, view, model)
    except (ValueError, KeyError, TypeError, IndexError, OverflowError):  # damaged file
      pass

  def _place(self, now, view, model):
    """Finds the tunnel. Returns what turns (north, east) of the map into (forward, right) of the car, None far from the map."""
    world, (lat, lon, heading) = self.world, view
    lat0, lon0 = world['origin']
    north, east = (lat - lat0) * DEGREE, (lon - lon0) * DEGREE * math.cos(math.radians(lat))
    if math.hypot(north, east) > 190:
      return None
    sine, cosine = math.sin(heading), math.cos(heading)

    def ahead(points):
      n, e = points[..., 0] - north, points[..., 1] - east
      return np.stack((n * cosine + e * sine, e * cosine - n * sine), axis=-1)

    lines = world['lines']
    if len(lines) and model is not None:
      target = road_shift(ahead(lines[:, :4].reshape(-1, 2, 2)), lines[:, 4], outer_lanes(model), lines[:, 5] if lines.shape[1] > 5 else None)
      self.shift += (target - self.shift) * (1 - math.exp(-min(max(now - self.shift_at, 0.), 1.) / 1.2))
      self.shift_at = now
    tunnels = world.get('tunnels', ())
    if len(tunnels) and not self.motion.estimated:  # a guessed place does not tell where a tunnel ends
      self.tunnel = locate(ahead(tunnels[:, :4].reshape(-1, 2, 2)) + (0, self.shift), tunnels[:, 4:],
                           ahead(lines[:, :4].reshape(-1, 2, 2)) + (0, self.shift) if len(lines) else (), model)
    self.located = not self.motion.estimated
    return ahead
