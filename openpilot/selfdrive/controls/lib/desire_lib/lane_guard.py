"""Two reasons to wait with a lane change: a vehicle that comes up in the other lane, and a line that must not be crossed.

Both only hold back. A lane change that has started goes on, whoever turns the wheel himself always gets there, and everything that was checked
before is still checked.
"""
import math

from opendbc.car.moving_contacts import ground_speed, turn_rate

# ---- from behind. Adapted from andy741217/carrotpilot rear_guard.py (KSDV1 97b46e2df). The distance is the one of UN R171: whoever comes from behind
# reacts after 1.4 s, then brakes with 3 m/s² and stays 1 s behind us.
REACTS, BRAKES, STAYS = 1.4, 3., 1.  # s, m/s², s
CLOSEST = 8.              # m between the two, also when the other one is slower
JAM = (15 / 3.6, 30 / 3.6), 4.5  # m/s, and m between the two at the lower one: only out of a lane that ends in a jam
LANE = 1.6, 5.4           # m to the side
WIDER = .02               # m per m of distance behind us
CARS = 6.9                # m from its middle to its front and from our front bumper to our rear
SLOWEST = 2.5             # m/s over ground, slower things are the roadside
STRAIGHT, NEAR = 1 / 500, 40.  # 1/m and m: in a sharper bend nobody knows which lane is ours further back
SURE, HOLD = .1, .7       # s that it is seen before it counts, and that it still counts when it is gone
RADAR_AGE = .3            # s
FAULTS = ('canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary')


def supported(cp):
  """The lists of the corner radars were only checked on this car."""
  from opendbc.car.hyundai.values import CAR, HyundaiFlags
  return cp.carFingerprint == CAR.KIA_EV6 and bool(cp.flags & HyundaiFlags.CANFD_HDA2)


def needed(faster, v_ego, jam=False):
  """m between the two when the lane change starts. faster: m/s that the other one is faster than we are."""
  closing = max(faster, 0.)
  (low, high), least = JAM
  closest = least + (CLOSEST - least) * min(max((v_ego - low) / (high - low), 0.), 1.) if jam else CLOSEST
  return max(faster * REACTS + closing ** 2 / (2 * BRAKES) + v_ego * STAYS, closest)


def coming(points, v_ego, steering_deg, jam=False):
  """[left, right], each None or (s until it is beside us, 0 when it is already, m behind us, m/s that it is faster) of the most urgent one."""
  turn = turn_rate(v_ego, steering_deg)
  bend = turn / max(v_ego, 1.)
  found = [None, None]
  for p in points:
    d, y, v = p.dRel, p.yRel, p.vRel
    if not (p.measured and d < 3. and all(map(math.isfinite, (d, y, v)))) or str(p.motion) in ('stands', 'oncoming', 'stopped'):
      continue
    if ground_speed(v_ego + v, y, turn) < SLOWEST or (abs(bend) > STRAIGHT and d < -NEAR):
      continue
    lateral, room, gap = y - bend * d ** 2 / 2, WIDER * max(-d, 0.), -d - CARS
    if not LANE[0] - min(room, .8) < abs(lateral) < LANE[1] + room or gap >= needed(v, v_ego, jam):
      continue
    row = 0. if gap <= 0 else gap / v if v > .5 else 99., max(gap, 0.), v
    i = int(lateral < 0)  # the radar counts to the left
    found[i] = min(found[i], row) if found[i] else row
  return found


class RearGuard:
  def __init__(self):
    self.reset()

  def reset(self):
    self.since, self.until = [None, None], [-math.inf, -math.inf]
    self.left = self.right = None

  def update(self, tracks, stamp, v_ego, steering_deg, now, jam=False):
    """tracks: liveTracks or None, stamp: s when it was published. Without the radars nothing is held back that was not before."""
    good = tracks is not None and 0. <= now - stamp < RADAR_AGE and not any(getattr(tracks.errors, name) for name in FAULTS)
    seen = coming(tracks.behind, v_ego, steering_deg, jam) if good else [None, None]
    shown = [self.left, self.right]
    for i, row in enumerate(seen):
      self.since[i] = None if row is None else now if self.since[i] is None else self.since[i]
      if row is not None and now - self.since[i] >= SURE - 1e-6:
        self.until[i], shown[i] = now + HOLD, row
      elif now >= self.until[i]:
        shown[i] = None
    self.left, self.right = shown


# ---- the painted lines, as the car's own camera calls them: colour * 10 + type
WHITE, YELLOW, BLUE = 1, 2, 3
DASHED, SOLID, UNDECIDED, EDGE, INNER_SOLID, INNER_DASHED, INNER_UNDECIDED, DOTS, BARRIER = range(9)
# s that a line has to stay dashed after a solid one. On two minutes of motorway at night the camera called the solid edge line dashed for up to 1.9 s
# several times and once for 5.5 s, so this makes mistakes rare and does not rule them out.
STAYS_SOLID = 4.
FIRST, LATELY = .6, 10.   # s, for a line that has not been solid lately, and how long lately is
YELLOW_MEMORY, YELLOW_PART = 4., .4  # s and part of the reports: white lines are called yellow for up to .9 s
LINE_AGE = .5             # s
# The route leaves here and there is room for a lane beyond the line: no edge line that is only called dashed. The dashes of an exit lane are short and
# thick, after a second or two the camera is undecided about them.
EXIT_ROOM, EXIT_STAYS = 4., 3.  # m from the line to the edge of the road, s that it may be crossed after it was dashed. A hard shoulder has up to 3.7 m
BREAK = .35               # s without a line in between that do not matter: a dashed one has gaps


class LineWatch:
  """One of the two lines of our lane. Solid at once, dashed only when it stays so."""
  def __init__(self):
    self.reset()

  def reset(self):
    self.last = self.dashed_since = self.seen = self.kind = None
    self.solid_at = self.exit_until = -math.inf
    self.yellow, self.reports, self.double = 0., 0., 0.
    self.code = 0

  def update(self, code, now, exits=False):
    """exits: the route leaves the road on this side right here."""
    dt = 0. if self.last is None else now - self.last
    if not 0. <= dt < 1.:
      self.reset()
      dt = 0.
    self.last = now
    colour, kind = divmod(int(code), 10)
    k = math.exp(-dt / YELLOW_MEMORY)
    self.yellow, self.reports, self.double = self.yellow * k, self.reports * k, self.double * k
    if colour not in (WHITE, YELLOW, BLUE) or kind in (UNDECIDED, INNER_UNDECIDED):
      if self.seen is None or now - self.seen > BREAK:
        self.dashed_since = None
        self.code = 0
      return
    self.seen = now
    self.reports += 1.
    self.yellow += colour == YELLOW
    self.double += kind in (INNER_SOLID, INNER_DASHED)
    if kind in (DASHED, INNER_DASHED, DOTS):
      # A single solid line is called a double one with the dashed line on our side as well. Only one that stays the same counts.
      if self.dashed_since is None or (kind == INNER_DASHED) != (self.kind == INNER_DASHED):
        self.dashed_since = now
      self.kind = kind
    else:
      self.dashed_since, self.solid_at, self.exit_until = None, now, -math.inf
    if exits and self.dashed_since is not None and kind in (DASHED, DOTS) and now - self.dashed_since >= FIRST - 1e-6:
      self.exit_until = now + EXIT_STAYS
    solid = not self.crossable(now)
    double = self.double > .5 * self.reports
    self.code = (YELLOW if self.is_yellow else colour if colour != YELLOW else WHITE) * 10 + (
      (INNER_SOLID if solid else INNER_DASHED) if double else SOLID if solid else DASHED)

  @property
  def is_yellow(self):
    return self.reports > 0 and self.yellow > YELLOW_PART * self.reports

  def crossable(self, now):
    if self.dashed_since is None:
      return False
    wait = STAYS_SOLID if self.dashed_since - self.solid_at < LATELY or self.kind == INNER_DASHED else FIRST
    return now - self.dashed_since >= wait - 1e-6

  def reason(self, now):
    """'' when it may be crossed, else 'yellow', 'double', 'solid' or 'unclear'."""
    if now < self.exit_until and not self.is_yellow:
      return ''
    if self.seen is None or now - self.seen > BREAK:
      return 'unclear'
    if self.is_yellow:
      return 'yellow'
    if self.crossable(now):
      return ''
    if self.dashed_since is not None and self.dashed_since - self.solid_at >= LATELY:
      return 'unclear'
    return 'double' if self.double > .5 * self.reports else 'solid'


def exit_room(model, ends=False):
  """[left, right]: whether a lane fits between our line and the edge of the road beside us. ends: our lane ends, so the main road is there. Its edge is
  far away and the model is not sure of it to a metre or so, then it is enough that a lane fits even if the edge is that much closer."""
  rows = []
  for line, edge, outer, sign in ((1, 0, 0, -1), (2, 1, 3, 1)):
    try:
      room = sign * (float(model.roadEdges[edge].y[0]) - float(model.laneLines[line].y[0]))
      doubt = float(model.roadEdgeStds[edge])
      fits = doubt >= 0 and (room >= EXIT_ROOM and doubt < .65 or ends and room - doubt >= EXIT_ROOM)
      rows.append(model.laneLineProbs[line] > .3 and (fits or model.laneLineProbs[outer] > .5))
    except (IndexError, TypeError, AttributeError):
      rows.append(False)
  return rows


class LaneMarks:
  def __init__(self):
    self.left, self.right = LineWatch(), LineWatch()
    self.known = False  # this car tells its lines at all
    self.stamp = 0

  def reset(self):
    """We are in another lane."""
    self.left.reset()
    self.right.reset()

  def update(self, car, now, exits=(False, False)):
    stamp = car.laneLineInfoMonoTime
    self.known |= stamp > 0
    if stamp <= 0 or not -.05 <= now - stamp * 1e-9 < LINE_AGE:
      self.reset()
    else:
      self.left.update(car.leftLaneLine, now, exits[0])
      self.right.update(car.rightLaneLine, now, exits[1])
