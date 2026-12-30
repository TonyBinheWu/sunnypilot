"""Keeps a little more room to a vehicle that drives very close beside us: up to 25 cm to the other side, within our own lane.

A small curvature is added to the one that is asked for anyway. It passes every limit of the lateral control and of the Panda afterwards, is
never more than .2 m/s² and only exists while a radar measures the vehicle, both lane lines are seen well and nobody is on the other side.
It does not avoid a collision: whoever drives into our lane has to be answered by the driver.
"""
from math import isfinite

MOST = .25                    # m to the side
NEAR, FULL = 1.15, .75        # m between the two bodies at which it starts and is complete
OUR_HALF, THEIR_HALF = .95, .95
FRONT_EDGE = .5               # m, the front radar sees the near edge of a vehicle beside, a corner radar its middle
AREA = -7., 6.                # m from the front bumper
LINE = .35                    # m that stay to the lane line on the other side
WIDTH = 2.7, 4.5              # m of a lane
SLOWEST, FASTEST = 40 / 3.6, 140 / 3.6
BEND = 1.                     # m/s² to the side, above it the lane is needed for the bend
CONFIRM, FORGET = .4, .6      # s
RATE = .12                    # m/s that the place moves
HOLD, PULL = .4, .25          # 1/s²: what the driving model answers with, and our own correction
ACCEL, JERK, LEAVE = .2, .3, 1.  # m/s², m/s³, m/s³ when it has to stop at once
FAULTS = ('canError', 'wrongConfig', 'radarFault', 'radarUnavailableTemporary')


def gaps(tracks, v_ego):
  """Room in metres to the nearest vehicle that drives beside us on the left and on the right, None without one."""
  left = right = None
  if any(getattr(tracks.errors, name) for name in FAULTS):
    return left, right
  for p in tracks.displayPoints if tracks.hasDisplayData else tracks.points:
    d, y = p.dRel, -p.yRel
    if not (p.measured and AREA[0] < d < AREA[1] and 1. < abs(y) < 4.2 and isfinite(p.vLead) and p.vLead > .5 * v_ego):
      continue
    source = str(p.radarSource)
    if source == 'frontRadar':
      if d < 0:
        continue
      room = abs(y) + FRONT_EDGE - OUR_HALF - THEIR_HALF
    elif source.startswith('corner') and not (source in ('corner180', 'corner235') and 0 <= d <= 1.):  # there the range is only clipped
      room = abs(y) - OUR_HALF - THEIR_HALF
    else:
      continue
    if y < 0:
      left = room if left is None else min(left, room)
    else:
      right = room if right is None else min(right, room)
  return left, right


def lane_place(model):
  """(our place to the right of the middle of the lane, its width), None unless both lines are seen well."""
  if len(model.laneLines) < 3 or len(model.laneLineProbs) < 3 or len(model.laneLineStds) < 3:
    return None
  if not all(model.laneLineProbs[i] >= .7 and 0 <= model.laneLineStds[i] <= .25 and len(model.laneLines[i].y) for i in (1, 2)):
    return None
  left, right = model.laneLines[1].y[0], model.laneLines[2].y[0]
  if not (isfinite(left) and isfinite(right) and left < 0 < right and WIDTH[0] <= right - left <= WIDTH[1]):
    return None
  return -(left + right) / 2, right - left


class GiveWay:
  def __init__(self):
    self.reset()

  def reset(self):
    self.goal = self.target = self.accel = self.curvature = 0.
    self.close = {-1: 0., 1: 0.}
    self.usual = self.place = None
    self.seen = -1e9

  def observe(self, now, dt, v_ego, tracks, model, blocked_left, blocked_right):
    """With every picture of the driving model. tracks: fresh liveTracks or None."""
    lane = lane_place(model)
    left, right = gaps(tracks, v_ego) if tracks is not None else (None, None)
    self.goal, self.place = 0., None
    for side, room in ((-1, left), (1, right)):
      self.close[side] = min(CONFIRM, self.close[side] + dt) if room is not None and room < NEAR else max(0., self.close[side] - dt * CONFIRM / FORGET)
    if lane is None:
      return
    self.place, width = lane
    if self.usual is None:
      self.usual = self.place
    elif not self.target and not any(self.close.values()):
      self.usual += (self.place - self.usual) * min(1., dt / 4.)  # where the model likes to drive
    side = -1 if self.close[-1] >= CONFIRM else 1 if self.close[1] >= CONFIRM else 0
    if not side or self.close[-1] >= CONFIRM and self.close[1] >= CONFIRM or (blocked_right if side < 0 else blocked_left):
      return
    room, other = (left, right) if side < 0 else (right, left)
    if room is None:
      return
    wanted = MOST * min(1., max(0., (NEAR - room) / (NEAR - FULL)))
    if other is not None:
      wanted = min(wanted, max(0., (other - room) / 2))  # the middle between two
    away = -side
    wanted = min(wanted, max(0., width / 2 - OUR_HALF - LINE - away * self.usual))
    self.goal = away * wanted

  def update(self, dt, v_ego, allowed):
    """Curvature to add, to the right is positive. allowed: steering is ours and nobody steers, signals or changes lanes."""
    ready = allowed and self.place is not None and SLOWEST <= v_ego <= FASTEST
    goal = self.goal if ready else 0.
    self.target += max(-RATE * dt, min(RATE * dt, goal - self.target))
    wanted = 0.
    if ready and self.target:
      wanted = HOLD * self.target + PULL * (self.target - (self.place - self.usual))
      # The way back is the model's, never push towards the vehicle
      wanted = min(ACCEL, max(0., wanted)) if self.target > 0 else max(-ACCEL, min(0., wanted))
    if not ready:
      self.target = 0.
    step = (JERK if ready else LEAVE) * dt
    self.accel += max(-step, min(step, wanted - self.accel))
    self.curvature = self.accel / max(v_ego, SLOWEST) ** 2
    return self.curvature
