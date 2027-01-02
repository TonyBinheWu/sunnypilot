"""A lane of ours that ends: from the acceleration lane onto a motorway or an expressway, and where a road loses a lane. When to signal, and to which side.

Four things tell it, whichever comes first:
- the map has our ramp join the road soon, and the camera sees that the barrier to the left is gone,
- the lane ahead gets narrower, with the edge of the road on one side and another lane on the other. On 116 recorded minutes this was seen four
  times, three of them with the signal of the driver some seconds later, the fourth in a sharp bend, which does not count any more,
- the line towards the main road turns from solid to dashed while the other one stays as it was.
A ramp that joins from the left is not recognized by the map alone.
"""
import numpy as np

KINDS = ('motorway', 'trunk')
ALSO = (*KINDS, 'primary')  # where a lane may end without a ramp
RAMP = 8.             # s on a ramp. Beside an exit the map takes us for a few seconds for somebody who leaves
NEAR, AFTER = 250., 12.  # m before the ramp joins, s after the map has us on the main road
SURE, GONE = .5, 2.  # s that only the left line is dashed, and that it is no longer
LONGEST = 20.         # s of driving, waiting in a jam does not count
SLOWEST = 1.          # m/s
JAM = 30 / 3.6
LEAD, LEAST = 8., 100.  # s and m at least before the ramp joins
OPEN = 3.5            # m from our line to the edge of the road: there is a lane beyond it
AGAIN = 30.           # s after one on the road itself
ENDS = .93, 5., 60.   # part of the width that is left ahead, from where to where in m
BEND, FAST = 10., 40 / 3.6  # degrees of the wheel and m/s, otherwise the width says little
DASHED, UNKNOWN = (10, 15), (-1, 0)


def open_sides(model):
  """Whether there is another lane on the (left, right) of ours, as the camera sees it."""
  try:
    left = float(model.laneLines[1].y[0]) - float(model.roadEdges[0].y[0]) > OPEN or model.laneLineProbs[0] > .5
    right = float(model.roadEdges[1].y[0]) - float(model.laneLines[2].y[0]) > OPEN or model.laneLineProbs[3] > .5
    return bool(left), bool(right)
  except (AttributeError, IndexError, TypeError, ValueError):
    return False, False


def ends(model, car):
  """Side to leave our lane to because it gets narrower ahead, else None."""
  try:
    if car.vEgo < FAST or abs(car.steeringAngleDeg) > BEND or min(model.laneLineProbs[1], model.laneLineProbs[2]) < .5:
      return None
    a, b = model.laneLines[1], model.laneLines[2]
    near, far = (float(np.interp(d, b.x, b.y) - np.interp(d, a.x, a.y)) for d in ENDS[1:])
  except (AttributeError, IndexError, TypeError, ValueError):
    return None
  if not 2.6 < near < 7.5 or far > ENDS[0] * near:
    return None
  left, right = open_sides(model)
  solid = tuple(int(getattr(car, name, 0)) % 10 == 1 and int(getattr(car, name, 0)) > 9 for name in ('leftLaneLine', 'rightLaneLine'))
  if left and not right and solid[1] and not solid[0]:
    return 'left'
  return 'right' if right and not left and solid[0] and not solid[1] else None


class Merging:
  def __init__(self):
    self.reset()

  def reset(self):
    self.ramp = self.main = None      # since when we are on the ramp, on the main road after it
    self.side, self.began, self.done = None, 0., False
    self.trying, self.since, self.seen = None, 0., 0.
    self.driven, self.last = 0., None
    self.changing = False

  def _place(self, now, road):
    """Whether the lane may end here."""
    if road is None:
      self.reset()
      return False
    if road.kind not in KINDS:
      self.reset()
      return False
    if road.link:
      if self.main is not None:  # another ramp, or the map takes a moment to decide
        if now - self.main > AFTER:
          self.reset()
        self.main = None
      self.ramp = now if self.ramp is None else self.ramp
      return now - self.ramp >= RAMP and road.joins is not None and road.joins <= NEAR
    if self.ramp is None:
      return False
    if self.main is None:
      if now - self.ramp < RAMP:
        self.reset()
        return False
      self.main = now
    if now - self.main > AFTER and self.side is None:
      self.reset()
      return False
    return True

  def update(self, now, road, car, changing=False, model=None):
    """Returns the side while it has to be signalled, else None. changing: a lane change is under way."""
    if self.side is not None and self.ramp is None:
      here = road is not None and road.kind in ALSO  # where the road loses a lane
    else:
      here = self._place(now, road)
      if self.ramp is None and self.done and now - self.seen > AGAIN:
        self.done = False
    dt, self.last = 0. if self.last is None else min(.5, max(0., now - self.last)), now
    if self.done:
      return None
    narrow = ends(model, car) if model is not None and road is not None and road.kind in ALSO else None
    soon = (here and road is not None and road.link and road.joins is not None and road.joins <= max(LEAST, LEAD * car.vEgo) and
            model is not None and open_sides(model)[0])
    if not here and self.side is None and narrow is None:
      self.trying = None
      return None
    left, right = int(getattr(car, 'leftLaneLine', -1)), int(getattr(car, 'rightLaneLine', -1))
    only = 'left' if here and left in DASHED and right not in UNKNOWN and right not in DASHED else None
    only = narrow or only or ('left' if soon else None)
    if self.side is None:
      if only != self.trying:
        self.trying, self.since = only, now
      if only is None or now - self.since < SURE or car.vEgo < SLOWEST:
        return None
      self.side, self.began, self.seen, self.driven, self.changing = only, now, now, 0., False
    self.driven += dt if car.vEgo > JAM else 0.
    if changing:
      self.changing, self.seen = True, now
      return self.side
    if only == self.side:
      self.seen = now
    if self.changing or now - self.seen > GONE or self.driven > LONGEST:
      self.side, self.done, self.seen = None, True, now  # we are over, or it went on as a lane of its own
    return self.side
