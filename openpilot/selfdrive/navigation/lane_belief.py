"""How likely each lane is ours, for lane changes by itself. ui/lane_place.py shows a lane only where a single answer fits at the moment. This one
goes on from what was seen before: it counts our lane changes and weighs what the camera sees every second. On 77 recorded minutes of motorway it
was sure for 94 % of the time whether we are in the inner lane, and did not contradict the next look in 99 % of them.
"""
from typing import NamedTuple

from openpilot.selfdrive.ui.lane_place import lane_candidates

EVERY = 1.            # s from look to look
OLD = 4.              # s that the map may be old
LEAK, WRONG = .015, .08  # that we are elsewhere after all, and that a look is wrong
CHANGING = ('laneChangeStarting', 'laneChangeFinishing')


class Road(NamedTuple):
  """What the map has below us."""
  time: float
  kind: str                     # of the way: 'motorway', 'trunk', ...
  link: bool                    # a ramp
  lanes: int | None             # that go our way, None with one or when the map does not tell
  exit: float | None = None     # m to the next exit of a motorway
  signals: tuple = ()           # m to the traffic lights ahead
  joins: float | None = None    # m until a ramp is the main road itself

  @property
  def motorway(self):
    return self.kind == 'motorway' and not self.link


class LaneBelief:
  def __init__(self):
    self.reset()

  def reset(self):
    self.chance, self.looked, self.changing = None, -1e9, None  # of the lanes from the left

  def _moved(self, side):
    step = -1 if side == 'left' else 1
    old = self.chance
    self.chance = [.8 * (old[i - step] if 0 <= i - step < len(old) else 0.) + .2 * old[i] for i in range(len(old))]
    self._even()

  def _even(self):
    total = sum(self.chance)
    self.chance = [value / total for value in self.chance] if total > 1e-9 else [1 / len(self.chance)] * len(self.chance)

  def update(self, now, road, model):
    """Returns the chances of the lanes from the left or None."""
    if road is None or not 0 <= now - road.time < OLD or road.link or not road.lanes or not 2 <= road.lanes <= 7 or model is None:
      self.reset()
      return None
    count = road.lanes
    if self.chance is None:
      self.chance = [1 / count] * count
    elif len(self.chance) != count:  # a lane begins or ends, mostly on the right
      self.chance = [.5 * value + .5 / count for value in (*self.chance, *[0.] * count)[:count]]
      self._even()
    meta = model.meta
    side = str(meta.laneChangeDirection) if str(meta.laneChangeState) in CHANGING else None
    if side in ('left', 'right'):
      self.changing = side
      return self.chance
    if self.changing is not None:
      self._moved(self.changing)
      self.changing, self.looked = None, now
    if not 0 <= now - self.looked < EVERY:
      self.looked = now
      fits = lane_candidates(count, model, (int(getattr(meta, 'leftLaneMark', 0)), int(getattr(meta, 'rightLaneMark', 0))))
      self.chance = [(1 - LEAK) * value + LEAK / count for value in self.chance]
      if fits:
        self.chance = [value * (1. if i + 1 in fits else WRONG) for i, value in enumerate(self.chance)]
        self._even()
    return self.chance
