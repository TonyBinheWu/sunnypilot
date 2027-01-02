"""Asks for a lane change by itself, only with its two switches, both off by default:

AutoLaneChange: passes a slow vehicle on a motorway from whichever lane we are in: on the left first, else on the right, and leaves the inner lane
again, which is for passing in Taiwan, sooner when somebody faster comes up behind us. Lanes that only speed up,
slow down or lead to an exit must not be used to pass there.
NavLaneChange: gets into the lane for the next exit, fork or turn of the route in time, one lane after the other, and out of a lane that ends
(merging.py), into a gap (merge_gap.py). Without it, or when it cannot, that one is at least signalled while Ev6NavSignal is on.

It only presses the indicator button, as somebody on the web page would (car/parked_indicator.py). The car lights the lamp, waits some seconds so
that the driver and the others see it, and only then does the ordinary lane change get to know about it, with all of its own checks: lines, blind spot,
vehicles from behind, and the driver who stops it with the wheel or the lever. Nothing here steers.

When to pass is the free place that is also suggested on the screen (ui/lane_suggestion.py) and depends on the driving style. For all of them more is
asked: a line that the car reads as dashed, no warning to the driver, and the rules for lines and for vehicles from behind switched on.
"""
import time

from openpilot.common.forced_offroad import fresh
from opendbc.car.moving_contacts import turn_rate
from openpilot.selfdrive.car.nav_signal import GO_AHEAD_KINDS, LANE_KINDS, TURN_KINDS, active_lanes, maneuver_side, pick_maneuver
from openpilot.selfdrive.car.parked_indicator import ROOT
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
from openpilot.selfdrive.navigation.lane_belief import CHANGING, OLD, LaneBelief
from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import CARS, FAULTS, STRAIGHT
from openpilot.selfdrive.navigation import merge_gap
from openpilot.selfdrive.navigation.merging import Merging
from openpilot.selfdrive.ui.lane_suggestion import LaneSuggester, lane, room, senses_rear, traffic
from openpilot.selfdrive.ui.vehicle_headings import radar_targets

PARAM, ROUTE_PARAM, SIGNAL_PARAMS = 'AutoLaneChange', 'NavLaneChange', ('CanfdBlinkerKick', 'Ev6NavSignal')
NEEDS = (('LaneLineCheck', 3), ('LaneChangeRearGuard', 1))  # without these rules it never asks
SERVICES = ('carControl', 'modelV2', 'radarState', 'liveTracks', 'longitudinalPlan', 'selfdriveState', 'driverMonitoringState', 'navInstructionCarrot',
            'navInstruction')
SLOWEST, SLOWEST_TOWN, SLOWEST_RAMP = 60 / 3.6, 35 / 3.6, 40 / 3.6
SURE = 1.             # s that the place has to be offered
PAUSE = 45.           # s from one passing to the next
SETTLE = 5.           # s after a change, for the lines and the lane that we are in
GIVEN_UP = 30.        # s after one that did not come about or that the driver stopped
DASHED = (10, 15)     # carState's lane line: white, dashed or double with the dashed one on our side
KINDS = TURN_KINDS
# m before the exit or the turn that it begins, by driving style: 3 sloth, 2 chill, 1 standard (also without styles), 0 hurry
MOTORWAY = {3: 6000., 2: 5000., 1: 4000., 0: 3000.}
TOWN = {3: 500., 2: 450., 1: 400., 0: 300.}
WAY_UP = {3: 2000., 2: 1800., 1: 1500., 0: 1000.}  # before a ramp onto a motorway
LEFT_FORK = 2000.     # m, to the left it would be the inner lane of a motorway for long
MORE, MORE_TOWN = 1000., 200.  # m for every further lane
NEAREST, NEAREST_TOWN, NEAREST_RAMP = 250., 120., 80.  # m, then it is too late
RAMP = 600.           # m before a fork of the ramp itself
OTHER_EXIT = 300.     # m, an exit that much earlier is another one
LIGHT = 60.           # m, a traffic light that much earlier is another junction
LAST_BLOCK = 250.     # m that the lane is fine in any case
INNER, THERE = .9, .5
EXTRA_EXIT = 1500.    # m, the outer lane may already be the one of the exit
EXTRA_ENTRY = 30.     # s that the number of lanes stayed, else the outer one may end after an entry
SEES = 10.            # s since the radar last saw anything at all. Without it an empty lane only means that nobody looks
# The queue for our exit: m before it, m ahead that count, m/s that it is slower than we are, its speed at most, m between two vehicles
QUEUE, QUEUE_AHEAD, QUEUE_SLOWER, QUEUE_SPEED, QUEUE_APART = 1500., (4., 100.), 6., 60 / 3.6, 6.
# Who comes up behind us in our lane: m to each side, m/s faster and s until he is there, or s behind us and m/s that he at least keeps up, and s each
BEHIND, COMES, PRESSES = 1.5, (8 / 3.6, 8.), (.8, -.5)
COMES_FOR, PRESSES_FOR = .5, 4.
PASSING = 15.         # s until the next slower vehicle on the right is reached: the inner lane is still needed


def wanted(params, param=PARAM):
  return params.get_bool(param) and all(params.get_int(name) == value for name, value in NEEDS)


def attentive(sm, now):
  """Nobody has to be told to look ahead. With driver monitoring switched off nobody is, and that does not hold anything back: the owner of the car
  decided so on 2027-01-02. The switches of this file are off by default."""
  if not fresh(sm, 'driverMonitoringState', 1., now):
    return False
  driver = sm['driverMonitoringState']
  return driver.dm2Disabled or not driver.lockout and str(driver.alertLevel) == 'none' and not driver.visionPolicyState.isDistracted


def dashed(line):
  """Read by the car's own camera, white and dashed. Whatever it is not sure of does not count."""
  return line in DASHED


def reach(road, kind, side, style):
  """m before the maneuver that the lane changes for it begin."""
  if road.motorway:
    return LEFT_FORK if side == 'left' else MOTORWAY.get(style, MOTORWAY[1])
  if road.kind == 'trunk' and kind not in GO_AHEAD_KINDS:
    return MOTORWAY.get(style, MOTORWAY[1]) / 2
  if kind == 'on ramp':
    return WAY_UP.get(style, WAY_UP[1])
  return TOWN.get(style, TOWN[1])


def further(chance, side):
  """How many lanes there are to cross beyond the next one, from the lane that is most likely ours."""
  ours = max(range(len(chance)), key=lambda i: chance[i])
  return max(0, (ours if side == 'left' else len(chance) - 1 - ours) - 1)


def ramp_side(car, lanes, maneuver):
  """On a ramp that forks, as into the two directions of a motorway: side of the lane that the route needs, or None. lanes: whether the route may use
  each of them, from the left. The lines tell where we are: solid on the outside, dashed between."""
  if maneuver is None or maneuver[1] not in LANE_KINDS or not NEAREST_RAMP < maneuver[0] <= RAMP or not 2 <= len(lanes) <= 3 or not any(lanes) or all(lanes):
    return None
  left, right = int(getattr(car, 'leftLaneLine', -1)), int(getattr(car, 'rightLaneLine', -1))
  if left <= 0 or right <= 0 or not (dashed(left) or dashed(right)):
    return None
  if dashed(left) and dashed(right):
    if len(lanes) != 3:
      return None  # there is another lane than those we know of
    ours = 1
  else:
    ours = len(lanes) - 1 if dashed(left) else 0
  if lanes[ours]:
    return None
  return 'right' if min((i for i, good in enumerate(lanes) if good), key=lambda i: abs(i - ours)) > ours else 'left'


def route_side(road, chance, maneuver, style):
  """Side of the next lane for the route or None when we are there, it is too early or too late."""
  if maneuver is None or chance is None:
    return None
  distance, kind, modifier = maneuver
  side = maneuver_side(kind, modifier, KINDS)
  if side is None:
    return None
  nearest = NEAREST if road.motorway else NEAREST_RAMP if kind == 'on ramp' else NEAREST_TOWN
  if not nearest < distance <= reach(road, kind, side, style) + (MORE if road.motorway else MORE_TOWN) * further(chance, side):
    return None
  # The outer lane may only turn off at a junction before: then the one beside it is enough
  light = not road.motorway and distance > LAST_BLOCK and any(0 < light < distance - LIGHT for light in road.signals)
  if side == 'left':
    return side if (sum(chance[2:]) > INNER if light else 1 - chance[0] > THERE) else None
  other = light or road.motorway and road.exit is not None and road.exit < distance - OTHER_EXIT
  # The outer lane may belong to an exit before ours, then the one beside it is enough, and only when we surely are not there
  return side if sum(chance[:-2 if other else -1]) > (INNER if other else THERE) else None


def through_lane(road, chance, steady):
  """Whether the lane on the right is surely one of the road itself. steady: s that the number of lanes did not change."""
  if sum(chance[:-2]) > INNER:
    return True  # not the outer one
  return steady >= EXTRA_ENTRY and (road.exit is None or road.exit > EXTRA_EXIT)


def queue(place, rows, speed):
  """Whether at least two vehicles one behind the other crawl in the lane there, much slower than we are."""
  found = []
  for d, y, v in sorted(rows, key=lambda row: row[0]):
    a, b = place(max(0., min(d, 60.)))
    if QUEUE_AHEAD[0] < d < QUEUE_AHEAD[1] and min(a, b) - .2 < y < max(a, b) + .2 and v is not None and v < min(QUEUE_SPEED, speed - QUEUE_SLOWER):
      if not found or d - found[-1] > QUEUE_APART:
        found.append(d)
  return len(found) >= 2


def leaves_inner(place, rows, speed):
  """Whether the lane on the right has room and nobody in it whom we would pass soon."""
  for d, y, v in rows:
    a, b = place(max(0., min(d, 60.)))
    if d > 0 and min(a, b) - .2 < y < max(a, b) + .2 and v is not None and speed - v > 1. and d / (speed - v) < PASSING:
      return False
  return room(place, rows, speed, None) is not None


class Behind:
  """Somebody faster in our own lane, or who follows very close for some time. Only radars that look back tell it."""
  def __init__(self):
    self.comes = self.presses = None

  def update(self, now, tracks, speed, steering_deg):
    comes = presses = False
    bend = turn_rate(speed, steering_deg) / max(speed, 1.)
    if tracks is not None and abs(bend) < STRAIGHT and not any(getattr(tracks.errors, name) for name in FAULTS):
      for p in tracks.behind:
        d, v = p.dRel, p.vRel
        gap = -d - CARS
        if not p.measured or str(p.motion) in ('stands', 'oncoming', 'stopped') or gap < 0 or abs(p.yRel - bend * d ** 2 / 2) > BEHIND:
          continue
        comes |= v > COMES[0] and gap / v < COMES[1]
        presses |= gap < PRESSES[0] * speed and v > PRESSES[1]
    self.comes = None if not comes else now if self.comes is None else self.comes
    self.presses = None if not presses else now if self.presses is None else self.presses
    return self.comes is not None and now - self.comes >= COMES_FOR or self.presses is not None and now - self.presses >= PRESSES_FOR


class AutoLaneChange:
  def __init__(self, params, send=None, clock=time.monotonic, signal=None, pace=None):
    self.params, self.clock = params, clock
    self.pace = pace or (lambda value: merge_gap.tell(value, clock()))
    self.signal = signal or (lambda row: atomic_json(ROOT / 'merge.json', row))
    self.merging, self.signalled, self.slow, self.fitting = Merging(), -1e9, None, merge_gap.Fitting()
    self.send = send or (lambda row: atomic_json(ROOT / 'request.json', row))
    self.suggester, self.belief = LaneSuggester(), LaneBelief()
    self.on = self.route = self.turns = False
    self.style, self.read_at, self.rear = None, -1e9, None
    self.wish, self.since, self.passed, self.next = None, 0., -1e9, -1e9
    self.asked, self.changing, self.stopped = False, False, False  # the one that was asked for last
    self.count, self.count_since = None, -1e9  # of the lanes
    self.behind = Behind()
    self.calm = False  # in a long tunnel nobody is passed, see road_manners.py
    self.joins_queue = self.queued = False  # whether the queue of an exit is joined at its end, and whether it is beside us without room
    self.saw = -1e9  # when the radar last had a target
    self.asked_at = -1e9
    self.why = ''
    self.road = None

  @property
  def active(self):
    """Whether the map is needed."""
    return bool((self.on or self.route or self.turns) and self.rear)

  def _read(self, now):
    if now - self.read_at < 1.:
      return
    self.read_at = now
    self.on, self.route = wanted(self.params), wanted(self.params, ROUTE_PARAM)
    self.turns = all(self.params.get_bool(name) for name in SIGNAL_PARAMS)
    self.style = self.params.get_int('LongitudinalPersonality') if self.params.get_bool('DrivingStyles') else None
    if (self.on or self.route or self.turns) and self.rear is None and (raw := self.params.get('CarParams')):
      from openpilot.cereal import car
      with car.CarParams.from_bytes(raw) as cp:
        self.rear = senses_rear(cp) and cp.carFingerprint == 'KIA_EV6'  # the guard for vehicles from behind was checked there

  def _follow(self, now, sm):
    """What became of the last one."""
    state = str(sm['modelV2'].meta.laneChangeState) if fresh(sm, 'modelV2', .5, now) else ''
    if state in CHANGING:
      self.changing = True
      self.stopped |= bool(sm['carState'].steeringPressed)
    elif self.changing and state:
      self.next = now + (GIVEN_UP if self.stopped else SETTLE)
      self.changing = self.stopped = self.asked = False

  def update(self, sm, now, road=None):
    """Returns the side that was asked for, mostly None. road: lane_belief.Road of the map or None."""
    self._read(now)
    if not self.active:
      self.wish = None
      self.suggester.reset()
      self.belief.reset()
      self.merging.reset()
      return None
    self._follow(now, sm)
    merge = self._merge(sm, now, road)
    self.road = road if road is not None and 0 <= now - road.time < OLD else None
    chance = self.belief.update(now, road, sm['modelV2'] if fresh(sm, 'modelV2', .5, now) else None)
    if merge is not None:
      wish = None  # the lane change knows about it from the signal
    else:
      wish = self._wish(sm, now, road if chance is not None else None, chance)  # else old, or nothing to choose from
    if wish is None or now < self.next or not self._may(sm, now, wish[0], road, wish[1]):
      self.wish = None
      return None
    if wish != self.wish:
      self.wish, self.since = wish, now
    if now - self.since < SURE:
      return None
    side, self.why = wish
    self.wish, self.asked, self.asked_at, self.next = None, True, now, now + GIVEN_UP
    if self.why in ('pass', 'yield'):  # and not back in front of him at once
      self.passed = now
    self.send({'stamp': self.clock(), 'side': side, 'auto': True})
    return side

  def _merge(self, sm, now, road):
    """Side to leave our lane to while it ends. It is signalled at once. go: with its switch the lane change may use the signal, see
    DesireHelper.merge, and the speed is fitted to a gap."""
    car = sm['carState']
    model = sm['modelV2'] if fresh(sm, 'modelV2', .5, now) else None
    side = self.merging.update(now, road if road is not None and 0 <= now - road.time < OLD else None, car, self.changing, model)
    if side is None:
      self.fitting.reset()
      return None
    if now - self.signalled >= .2:
      self.signalled = now
      control = sm['carControl']
      go = (self.route and car.canValid and control.latActive and control.longActive and not car.brakePressed and
            not car.gasPressed and attentive(sm, now))
      self.signal({'time': self.clock(), 'side': side, 'go': bool(go)})
      slow = None
      if go and not self.changing and model is not None and fresh(sm, 'radarState', .5, now):
        tracks = sm['liveTracks'] if fresh(sm, 'liveTracks', .35, now) else None
        slow = self.fitting.update(now, traffic(sm['radarState'], tracks, model, car), lane(model, side), float(car.vEgo))
      if slow is not None or self.slow is not None:
        self.pace(slow)
      self.slow = slow
    return side

  def _wish(self, sm, now, road, chance):
    """(side, what for) or None."""
    self.queued = False
    count = None if chance is None else len(chance)
    if count != self.count:
      self.count, self.count_since = count, now
    maneuver = pick_maneuver(sm, now)
    begins = 0.
    if self.route and self.road is not None and self.road.link and (side := ramp_side(sm['carState'], active_lanes(sm, now), maneuver)) is not None:
      self.suggester.reset()
      return side, 'route'
    if road is not None and maneuver is not None and (turns := maneuver_side(maneuver[1], maneuver[2], KINDS)) is not None:
      begins = reach(road, maneuver[1], turns, self.style)
    if road is not None and self.route and (side := route_side(road, chance, maneuver, self.style)) is not None:
      self.suggester.reset()
      return side, 'route'
    if fresh(sm, 'liveTracks', .35, now) and radar_targets(sm['liveTracks']):
      self.saw = now
    if self.route and self.joins_queue and road is not None and road.motorway and maneuver is not None and begins > 0 and turns == 'right':
      if NEAREST < maneuver[0] < QUEUE and fresh(sm, 'radarState', .5, now) and now - self.saw < SEES:
        car, model = sm['carState'], sm['modelV2']
        place, tracks = lane(model, 'right'), sm['liveTracks'] if fresh(sm, 'liveTracks', .35, now) else None
        rows = traffic(sm['radarState'], tracks, model, car)
        if place is not None and dashed(int(getattr(car, 'rightLaneLine', -1))) and queue(place, rows, float(car.vEgo)):
          if room(place, rows, float(car.vEgo), None) is not None:
            self.suggester.reset()
            return 'right', 'queue'
          self.queued = True
    motorway = self.on and not self.calm and road is not None and road.motorway and now - self.saw < SEES
    near = begins > 0 and maneuver[0] < begins
    tracks = sm['liveTracks'] if fresh(sm, 'liveTracks', .35, now) else None
    pressed = self.behind.update(now, tracks if motorway and chance[0] > INNER else None, float(sm['carState'].vEgo), float(sm['carState'].steeringAngleDeg))
    sides = ('left', 'right') if motorway and through_lane(road, chance, now - self.count_since) else ('left',)
    value = self.suggester.update(sm, now, rear_sensed=True, enabled=motorway, turn_near=near, style=self.style, sides=sides)
    if not motorway:
      return None
    if value is not None and value['phase'] == 'offer' and value['side'] in sides and not pressed:
      return (value['side'], 'pass') if now - self.passed >= PAUSE else None
    if chance[0] > INNER and not (near and turns == 'left') and fresh(sm, 'radarState', .5, now):
      car, model = sm['carState'], sm['modelV2']
      place = lane(model, 'right')
      if place is not None and model.meta.laneChangeAvailableRight:
        rows = traffic(sm['radarState'], tracks, model, car)
        if leaves_inner(place, rows, float(car.vEgo)):
          return 'right', 'inner'
        if pressed and room(place, rows, float(car.vEgo), None) is not None:  # there is room, even if it is slower there
          return 'right', 'yield'
    return None

  @staticmethod
  def _may(sm, now, side, road, why):
    car, control = sm['carState'], sm['carControl']
    slowest = SLOWEST_RAMP if road.link else SLOWEST if road.kind in ('motorway', 'trunk') else SLOWEST_TOWN
    return (car.canValid and car.vEgo >= slowest and control.latActive and control.longActive and
            not car.steeringPressed and not car.brakePressed and not car.gasPressed and not getattr(car, side + 'Blindspot', False) and
            not (car.leftBlinker or car.rightBlinker) and dashed(int(getattr(car, side + 'LaneLine', -1))) and attentive(sm, now) and
            fresh(sm, 'selfdriveState', .5, now) and str(sm['selfdriveState'].alertSize) in ('none', 'small'))
