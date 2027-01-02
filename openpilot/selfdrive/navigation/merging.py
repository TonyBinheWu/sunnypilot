"""From the acceleration lane onto a motorway or an expressway: when to signal left.

The map tells that we came up a ramp and that it joins soon. The camera of the car tells where: the line towards the main road turns from solid to
dashed while the other one stays as it was. In the recordings that was 4 to 8 s before the map had us on the main road. Only to the left: a dashed
line on the right is mostly the other lane of the ramp itself, and a ramp that joins from the left is not recognized.
"""
KINDS = ('motorway', 'trunk')
RAMP = 8.             # s on a ramp. Beside an exit the map takes us for a few seconds for somebody who leaves
NEAR, AFTER = 250., 12.  # m before the ramp joins, s after the map has us on the main road
SURE, GONE = .5, 1.5  # s that only the left line is dashed, and that it is no longer
LONGEST = 15.         # s
SLOWEST = 40 / 3.6
DASHED, UNKNOWN = (10, 15), (-1, 0)


class Merging:
  def __init__(self):
    self.reset()

  def reset(self):
    self.ramp = self.main = None      # since when we are on the ramp, on the main road after it
    self.side, self.began, self.done = None, 0., False
    self.trying, self.since, self.seen = None, 0., 0.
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

  def update(self, now, road, car, changing=False):
    """Returns 'left' while it has to be signalled, else None. changing: a lane change is under way."""
    here = self._place(now, road)
    if self.done or not here and self.side is None:
      return None
    left, right = int(getattr(car, 'leftLaneLine', -1)), int(getattr(car, 'rightLaneLine', -1))
    only = 'left' if left in DASHED and right not in UNKNOWN and right not in DASHED else None
    if self.side is None:
      if only != self.trying:
        self.trying, self.since = only, now
      if only is None or now - self.since < SURE or car.vEgo < SLOWEST:
        return None
      self.side, self.began, self.seen = only, now, now
    if changing:
      self.changing, self.seen = True, now
      return self.side
    if only == self.side:
      self.seen = now
    if self.changing or now - self.seen > GONE or now - self.began > LONGEST:
      self.side, self.done = None, True  # we are over, or it went on as a lane of its own
    return self.side
