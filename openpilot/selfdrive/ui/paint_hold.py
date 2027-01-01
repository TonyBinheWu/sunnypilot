"""The painted lines that the C4's camera really saw (onroad/scene_road_paint.py), kept for the cockpit between two pictures.

A picture is looked at every one to two seconds and shows 4 to 30 m. Each line is kept as the stretch of the road that was seen and its distance to
the lane line or road edge it lies along, and moves back with our own speed. Nothing is drawn where nothing was seen. Display only.
"""
import numpy as np

from openpilot.selfdrive.ui.onroad.scene_road_paint import FORWARD, RED, WHITE, YELLOW, changing_lanes

COLORS = {WHITE: 0, YELLOW: 1, RED: 2}
NEAR, FAR, BEHIND = float(FORWARD[0]), float(FORWARD[-1]), -12.  # m
LATE = 1.5           # s old at most when it arrives
ASIDE, BENT = .9, .25  # m from its guide, and that it may wander along it
JOIN = .8            # m between two pieces that are one
LONGEST = 3.         # s without a picture


def guide(model, index):
  """(xs, ys) of the line that a stroke was looked for along, None when it is not known well now."""
  if index < 4:
    if index >= len(model.laneLines) or not model.laneLineProbs[index] > .5:
      return None
    line = model.laneLines[index]
  else:
    if index - 4 >= len(model.roadEdges) or not 0 <= model.roadEdgeStds[index - 4] < .5:
      return None
    line = model.roadEdges[index - 4]
  xs, ys = np.asarray(line.x, dtype=float), np.asarray(line.y, dtype=float)
  return (xs, ys) if len(xs) > 1 and len(xs) == len(ys) and np.isfinite(ys).all() and (np.diff(xs) > 0).all() else None


class PaintHold:
  def __init__(self):
    self.reset()

  def reset(self):
    self.eof, self.last, self.seen, self.rows = 0, None, None, []  # rows: [guide, color, from, to, to the right of the guide]

  def update(self, now, packet, clock, model, speed):
    """packet: read_paint(). clock: the camera's clock now. model: a fresh one or None. Returns the rows for the cockpit."""
    dt = 0. if self.last is None else now - self.last
    if model is None or not 0 <= dt < 1. or changing_lanes(model):
      self.reset()  # the lines get other numbers while we cross one
      self.last, self.eof = now, packet[0]  # and what was seen before has the old ones
      return []
    self.last = now
    driven = max(0., speed) * dt
    for row in self.rows:
      row[2] -= driven
      row[3] -= driven
    eof, strokes = packet
    age = clock - eof * 1e-9
    if eof and eof != self.eof and 0 <= age < LATE:
      self._take(strokes, max(0., speed) * age, model)
      self.eof, self.seen = eof, now
    if self.seen is None or now - self.seen > LONGEST:
      self.rows = []
    self.rows = [row for row in self.rows if row[3] > BEHIND]
    return [[index, color, round(max(a, BEHIND), 1), round(b, 1), round(aside, 2)] for index, color, a, b, aside in self.rows][:48]

  def _take(self, strokes, back, model):
    near, far = NEAR - back, FAR - back
    kept = []
    for row in self.rows:  # this picture tells again what is on that part of the road
      for a, b in ((row[2], min(row[3], near)), (max(row[2], far), row[3])):
        if b - a > .3:
          kept.append([*row[:2], a, b, row[4]])
    for index, color, points in strokes:
      line = guide(model, index)
      if line is None or color not in COLORS:
        continue
      z, x = np.asarray(points, dtype=float).T
      aside = x - np.interp(z, *line)
      if np.ptp(aside) > 2 * BENT or abs(np.median(aside)) > ASIDE:
        continue
      kept.append([index, COLORS[color], float(z[0]) - back, float(z[-1]) - back, float(np.median(aside))])
    kept.sort(key=lambda row: (row[0], row[1], row[2]))
    self.rows = []
    for row in kept:
      last = self.rows[-1] if self.rows else None
      if last is not None and last[:2] == row[:2] and row[2] - last[3] < JOIN and abs(row[4] - last[4]) < .2:
        last[3], last[4] = max(last[3], row[3]), row[4]
      else:
        self.rows.append(row)
