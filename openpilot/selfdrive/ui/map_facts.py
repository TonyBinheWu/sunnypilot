"""What the map tells about our road, for the device and the cockpit. Display only, never read by the planner.

One hint at a time: what comes first on the road, then the next exit, then how long the bridge still is. A nearer traffic light comes first.
"""
import json
import math

import numpy as np

from openpilot.selfdrive.navigation.road_facts import FILE

AGE = 3.                    # s
GLIDE = 1.5                 # s in which a jump of a distance is made up for
JUMP = 40.                  # m, more is another one
RISE = 1.2                  # s that the walls of a bridge take
NEAR_BRIDGE, SHOWN = 20., 120.  # m before it that they rise, m that are drawn
ZEBRA = 80.
EXIT = 2000.
SIDE, NARROW, WIDE = 6.5, 2.6, 14.  # m from our way to the edge of a bridge where the camera does not tell


class FactReader:
  def __init__(self, path=FILE):
    self.path, self.stamp, self.row, self.due = path, None, None, 0.

  def read(self, now):
    """The last row, None when it is old."""
    try:
      if now >= self.due or now < self.due - 1.:
        self.due = now + .3
        stamp = self.path.stat().st_mtime_ns
        if stamp != self.stamp:
          self.row, self.stamp = json.loads(self.path.read_bytes()), stamp
      return self.row if self.row is not None and 0 <= now - self.row['time'] <= AGE else None
    except (OSError, ValueError, KeyError, TypeError):
      self.row = None
      return None


def edges(model):
  """Where the camera sees the edges of the road beside our way: (left, right) in metres, None for a side it does not see."""
  result = [None, None]
  way = model.position
  for i, (edge, std) in enumerate(zip(model.roadEdges, model.roadEdgeStds, strict=False)):
    if 0 <= std < .8 and len(edge.x) > 1 and len(way.x) > 1:
      z = np.arange(6., 36., 5.)
      result[i] = float(np.median(np.interp(z, edge.x, edge.y) - np.interp(z, way.x, way.y)))
  return result


class MapFacts:
  def __init__(self, reader=None):
    self.reader = reader or FactReader()
    self.last, self.kept, self.rise, self.span = None, [], 0., None
    self.sides = [-SIDE, SIDE]
    self.clear()

  def clear(self):
    self.lanes = None                # that go our way
    self.motorway = False
    self.hint = self.limit = None    # {'kind', 'distance', ...} of the one that is told, km/h
    self.zebras = ()                 # m
    self.bridge = None               # start, end, how far its walls are up, left and right edge

  def update(self, now, speed, signal=None, seen=(None, None)):
    """signal: m to the traffic light that is told, seen: edges() of the camera."""
    dt = 0. if self.last is None else max(0., min(now - self.last, 1.))
    self.last = now
    self.clear()
    row = self.reader.read(now)
    if not math.isfinite(speed):
      speed = 0.
    moved = speed * dt
    old, self.kept = self.kept, []

    def glide(kind, distance):
      """From the map once a second, in between and over its small jumps with the speed of the car."""
      distance -= speed * (now - row['time'])
      near = min((d - moved for k, d in old if k == kind), key=lambda d: abs(d - distance), default=None)
      if near is not None and dt < 1. and abs(near - distance) < JUMP:
        distance = near + (distance - near) * min(1., dt / GLIDE)
      self.kept.append((kind, distance))
      return distance

    span = None
    try:
      if row is not None:
        self.limit = row['limit']
        self.lanes, self.motorway = row.get('lanes'), row.get('motorway') is True
        points = [(glide(kind, distance), kind, value) for distance, kind, value in row['points']]
        self.zebras = tuple(d for d, kind, _ in points if kind == 'zebra' and 2 < d <= ZEBRA)
        told = [{'kind': kind, 'distance': d, 'limit': value} for d, kind, value in sorted(points) if kind != 'zebra' and d > 4]
        if row['exit'] is not None:
          distance, name, lanes = row['exit']
          distance = glide('exit', distance)
          if 10 < distance <= EXIT:
            told.append({'kind': 'exit', 'distance': distance, 'name': name, 'lanes': lanes})
        if row['bridge'] is not None:
          span = [glide('start', row['bridge'][0]), glide('end', row['bridge'][1])]
          if span[0] < 5 and span[1] > 30:
            told.append({'kind': 'elevated' if row['bridge'][2] else 'bridge', 'distance': span[1]})
        first = told[0] if told else None
        if first is not None and (signal is None or first['kind'] in ('camera', 'rail', 'rough') and first['distance'] < signal):
          self.hint = first
    except (KeyError, TypeError, ValueError, IndexError):
      self.hint = self.limit = self.lanes = span = None
      self.motorway = False
      self.zebras = ()
    if span is None and self.span is not None:  # its walls go down where it was
      span = [self.span[0] - moved, min(self.span[1] - moved, SHOWN)] if self.rise > 0 else None
      up = False
    else:
      up = span is not None and span[0] < NEAR_BRIDGE and span[1] > 0
    self.span = span
    self.rise = max(0., min(1., self.rise + (dt if up else -dt) / RISE))
    for i, side in enumerate((-1, 1)):
      wanted = SIDE if seen[i] is None else min(WIDE, max(NARROW, seen[i] * side + .3))
      self.sides[i] += (side * wanted - self.sides[i]) * min(1., dt / 1.5)
    if self.rise > 0 and span is not None:
      self.bridge = (span[0], span[1], self.rise * self.rise * (3 - 2 * self.rise), self.sides[0], self.sides[1])

  def shared(self):
    """For the cockpit."""
    hint = self.hint and {**self.hint, 'distance': round(self.hint['distance'], 1)}
    return {'hint': hint, 'limit': self.limit, 'zebras': [round(d, 1) for d in self.zebras],
            'sides': [round(side, 1) for side in self.sides], 'bridge': self.bridge and [round(v, 2) for v in self.bridge]}


def far(distance, metric=True):
  """In steps, so that the number does not run."""
  if not metric:
    if distance >= 320:
      return f'{distance / 1609.34:.1f} mi'
    return f'{max(50, round(distance * 3.28084 / 50) * 50)} ft'
  if distance >= 975:
    return f'{distance / 1000:.1f} km'
  step = 50 if distance >= 300 else 10
  return f'{max(step, round(distance / step) * step)} m'
