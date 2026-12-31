"""In which lane we drive. The map tells how many lanes go our way, the camera what is beside us. Display only.

Only shown when both leave a single answer that lasts. The camera sees no further than one lane to each side, so in the middle of a wide road there is none.
"""
from math import isfinite

import numpy as np

SURE, LOST = 1.5, 4.0      # s until it is shown, and that it stays without an answer
SEEN, UNSEEN = .6, .2      # probability of the line beyond the next lane
EDGE = .5                  # m that the edge of the road may be off
SHOULDER = 1.2             # m, a wider one could be another lane


def lane_candidates(total, model, marks):
  """Numbers from the left that fit. marks: smoothed codes of the left and the right line, colour * 10 + type, 0 unknown."""
  if not total or not 2 <= total <= 7 or len(model.laneLines) < 4 or len(model.laneLineProbs) < 4:
    return ()
  probs, near = model.laneLineProbs, [line.y[0] if len(line.y) else float('nan') for line in model.laneLines]
  if not (probs[1] > .5 and probs[2] > .5 and all(isfinite(y) for y in near[1:3]) and 2.4 < near[2] - near[1] < 4.8):
    return ()
  width, rows = near[2] - near[1], set(range(1, total + 1))
  edges = [None, None]
  for i in range(min(2, len(model.roadEdges), len(model.roadEdgeStds))):
    edge = model.roadEdges[i]
    if 0 <= model.roadEdgeStds[i] < EDGE and len(edge.x) > 1:
      edges[i] = float(np.interp(10., edge.x, edge.y))
  for side, prob, line, edge, mark in ((-1, probs[0], near[1], edges[0], marks[0]), (1, probs[3], near[2], edges[1], marks[1])):
    solid, yellow = mark % 10 in (1, 3, 4, 8) and mark > 0, mark // 10 == 2
    outmost = 1 if side < 0 else total
    if prob > SEEN and not (yellow and side < 0):
      rows.discard(outmost)
    beyond = None if edge is None else side * (edge - line)  # m of road beyond our line
    if (yellow and side < 0 and solid) or (beyond is not None and beyond < SHOULDER) or (solid and prob < UNSEEN and beyond is not None and beyond < width):
      rows &= {outmost}
  return tuple(sorted(rows))


class LanePlace:
  def __init__(self):
    self.reset()

  def reset(self):
    self.value = self.trying = None  # (number from the left, how many)
    self.since = self.seen = 0.

  def update(self, now, total, model, marks=(0, 0), changing=False):
    """Returns (lane, lanes) or None."""
    rows = () if model is None or changing else lane_candidates(total, model, marks)
    found = (rows[0], total) if len(rows) == 1 else None
    if changing or (self.value is not None and total != self.value[1]):
      self.value = None
    if found != self.trying:
      self.trying, self.since = found, now
    if found is not None and now - self.since >= SURE:
      self.value, self.seen = found, now
    elif self.value is not None and (now - self.seen > LOST or found is not None and found != self.value or now < self.seen):
      self.value = None
    return self.value
