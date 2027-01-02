"""Tells the driver when the vehicle ahead is slow and the lane beside has room, and where. Never changes lanes and never switches the indicator:
the driver looks, signals and thereby decides, and the lane change checks everything itself as before. Shared by the device and the cockpit app.
"""
from math import exp, isfinite

import numpy as np

from openpilot.common.forced_offroad import fresh
from openpilot.common.lane_change_notice import direction_name
from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA

SLOWEST, FASTEST = 45 / 3.6, 135 / 3.6
SLOWER, SHARE = 9 / 3.6, .10     # m/s and part of the set speed that the lead is slower at least
FOLLOWING = 3.                   # s, further away it does not hold us up
LEAD_MOVES, LEAD_BRAKES = 25 / 3.6, -.7  # below it is a queue, m/s² it rather stops for something
FASTER, FURTHER = 1.5, 25.       # m/s or m that the other lane is better
SLOW_FOR, FREE_FOR, LOST_FOR = 3., 1.5, .7  # s
SHOWN_FOR, QUIET, AFTER = 15., 45., 8.     # s it is offered, then not again, and after a lane change
# How readily it is offered in a driving style: (m/s, part of the set speed, s), None: never. Without styles and in the standard one as above
READY = {0: (7 / 3.6, .07, 2.), 2: (15 / 3.6, .18, 5.), 3: None}
CAR = 4.7                        # m
AREA = -8., 45.                  # m of the lane beside that are painted
STEERING = 25.                   # degrees of the wheel, a bend
SIDES = {'left': (0, 1, -1), 'right': (3, 2, 1)}  # outer line, inner line, to the right


def lane(model, side):
  """Function of the distance from our front bumper: (inner edge, outer edge) of the lane beside us in metres to the right, None without one."""
  outer, inner, sign = SIDES[side]
  if len(model.laneLines) < 4 or len(model.laneLineProbs) < 4 or model.laneLineProbs[inner] < .5:
    return None
  near = model.laneLines[inner]
  xs, a = np.asarray(near.x, dtype=float), np.asarray(near.y, dtype=float)
  if len(xs) < 5 or len(xs) != len(a) or not (np.isfinite(a).all() and (np.diff(xs) > 0).all()):
    return None
  b = np.asarray(model.laneLines[outer].y, dtype=float)
  # The line beyond the next lane is often doubtful, lanes are about as wide as ours
  if model.laneLineProbs[outer] < .4 or len(b) != len(a) or not 2.6 < sign * (b[0] - a[0]) < 4.6:
    b = a + sign * 3.4
  return lambda d: (float(np.interp(d + RADAR_TO_CAMERA, xs, a)), float(np.interp(d + RADAR_TO_CAMERA, xs, b)))


def traffic(radar, tracks, model, car):
  """(forward from the front bumper, right, speed over ground or None) of all that is measured, the same vehicle several times."""
  from openpilot.selfdrive.ui.vehicle_headings import radar_targets
  rows = [(d, y, v) for _, d, y, v in radar_targets(tracks)] if tracks is not None else []
  for group in ((radar.leadOne, radar.leadTwo, radar.leadLeft, radar.leadRight), radar.leadsLeft, radar.leadsCenter, radar.leadsRight):
    rows += [(lead.dRel, -lead.yRel, lead.vLead) for lead in group if lead.status]
  rows += [(lead.x[0] - RADAR_TO_CAMERA, lead.y[0], lead.v[0] if len(lead.v) else None) for lead in model.leadsV3
           if lead.prob > .5 and len(lead.x) and len(lead.y)]
  for prefix, sign in (('displayRearLeft', -1), ('displayRearRight', 1)):
    d, y = getattr(car, prefix + 'Distance', 0), getattr(car, prefix + 'Lateral', 0)
    if d > 0 and y > 0:
      rows.append((-d, sign * y, None))
  return rows


def room(place, rows, speed, lead, offered=False):
  """Middle of the free place beside us in metres from our front bumper, None without one that is worth it and safe to offer.
  lead: (distance, speed) or None when only the room counts. offered: it is shown already and does not go for a small change."""
  keep = .7 if offered else 1.
  low, high = -30., 60.
  for d, y, v in rows:
    a, b = place(max(0., min(d, 60.)))
    if not min(a, b) - .2 < y < max(a, b) + .2:
      continue
    if d >= -2.:
      closing = max(0., speed - v) if v is not None and isfinite(v) else 0.
      if d - 3. * closing < keep * max(8., .5 * speed):
        return None
      if lead is not None and d < 80. and not (v is not None and v >= lead[1] + (FASTER if keep == 1. else 0.) or d > lead[0] + keep * FURTHER):
        return None
      high = min(high, d)
    else:
      gap = -d - CAR - CAR / 2  # behind, its middle is measured
      if v is None or not isfinite(v):
        if gap < 20.:
          return None
      elif gap - 4. * max(0., v - speed) < keep * max(4., .25 * speed):
        return None
      low = max(low, d + CAR / 2)
  low, high = low + 1.5 + CAR / 2, high - 1.5 - CAR / 2
  return None if low > high else min(high, max(low, 0.))


class LaneSuggester:
  def __init__(self):
    self.reset()

  def reset(self):
    self.last, self.sides = None, tuple(SIDES)
    self.slow = 0.
    self.free = {'left': 0., 'right': 0.}
    self.side, self.since, self.lost, self.quiet, self.value = None, 0., 0., 0., None

  def _paint(self, place, middle, side, phase):
    rows = [(d, *place(max(d, 0.))) for d in np.linspace(*AREA, 8)]
    a, b = place(max(middle, 0.))
    ahead = place(max(middle, 0.) + 6.)
    return {'side': side, 'phase': phase, 'ahead': round(middle, 1), 'right': round((a + b) / 2, 2),
            'heading': round(float(np.arctan2(sum(ahead) / 2 - (a + b) / 2, 6.)), 3),
            'lane': [[round(float(d), 1), round(p, 2), round(q, 2)] for d, p, q in rows]}

  def update(self, sm, now, *, rear_sensed, enabled=True, turn_near=False, style=None, sides=tuple(SIDES)):
    """rear_sensed: the car measures what comes from behind. Returns what to show or None:
    sides: that may be offered at all. phase 'offer' while the driver may signal, 'go' or 'wait' while the driver signals and the place is free or not."""
    dt = 0. if self.last is None else now - self.last
    if not 0. <= dt < 1.:
      self.reset()
      dt = 0.
    self.last, self.sides = now, sides
    ready = READY.get(style, (SLOWER, SHARE, SLOW_FOR))
    self.value = self._update(sm, now, dt, rear_sensed and ready is not None, turn_near, ready or (SLOWER, SHARE, SLOW_FOR)) if enabled else None
    return self.value

  def _update(self, sm, now, dt, rear_sensed, turn_near, ready):
    slower, share, slow_for = ready
    if not all(fresh(sm, service, .5, now) for service in ('carState', 'carControl', 'modelV2', 'radarState')):
      self.side = None
      return None
    car, control, model, radar = (sm[service] for service in ('carState', 'carControl', 'modelV2', 'radarState'))
    if not car.canValid or car.canTimeout or not control.latActive or str(car.gearShifter) != 'drive' or not SLOWEST <= car.vEgo <= FASTEST:
      self.slow, self.side = 0., None
      return None
    if str(model.meta.laneChangeState) in ('laneChangeStarting', 'laneChangeFinishing'):
      self.slow, self.side, self.quiet = 0., None, max(self.quiet, now + AFTER)
      return None
    tracks = sm['liveTracks'] if fresh(sm, 'liveTracks', .35, now) else None
    speed, rows, places = float(car.vEgo), traffic(radar, tracks, model, car), {side: lane(model, side) for side in SIDES}
    allowed = {'left': model.meta.laneChangeAvailableLeft and not car.leftBlindspot,
               'right': model.meta.laneChangeAvailableRight and not car.rightBlindspot}

    signal = 'left' if car.leftBlinker and not car.rightBlinker else 'right' if car.rightBlinker and not car.leftBlinker else \
             direction_name(model.meta.laneChangeDirection) if str(model.meta.laneChangeState) == 'preLaneChange' else ''
    if signal:
      self.side, self.slow = None, 0.
      self.quiet = max(self.quiet, now + AFTER)
      if places[signal] is None or turn_near:
        return None
      middle = room(places[signal], rows, speed, None)
      go = middle is not None and allowed[signal] and not model.meta.laneChangeTrafficBlocked
      return self._paint(places[signal], 0. if middle is None else middle, signal, 'go' if go else 'wait')

    lead, wanted = radar.leadOne, float(car.vCruise) / 3.6
    slow = (lead.status and control.longActive and 0 < car.vCruise < 200 and rear_sensed and not turn_near and abs(car.steeringAngleDeg) < STEERING
            and LEAD_MOVES < lead.vLead < wanted - max(slower, share * wanted) and lead.aLeadK > LEAD_BRAKES
            and 0 < lead.dRel < FOLLOWING * speed and -1.5 < speed - lead.vLead < 3.)
    if slow and fresh(sm, 'longitudinalPlan', .5, now) and int(getattr(sm['longitudinalPlan'], 'trafficState', 0)) == 1:
      slow = False  # a red light ahead
    self.slow = min(slow_for + 1., self.slow + dt) if slow else max(0., self.slow - 2 * dt)
    found = {}
    for side in SIDES:
      line = int(getattr(car, side + 'LaneLine', 0))
      crossable = line < 0 or line // 10 != 2 and line % 10 in (0, 5)  # neither yellow nor solid as far as the car tells
      if side in self.sides and allowed[side] and crossable and places[side] is not None:
        found[side] = room(places[side], rows, speed, (lead.dRel, lead.vLead), offered=side == self.side)
      self.free[side] = min(FREE_FOR, self.free[side] + dt) if found.get(side) is not None else 0.
    if self.side is not None:
      if not allowed[self.side] or places[self.side] is None or room(places[self.side], rows, speed, None, offered=True) is None:
        self.lost = LOST_FOR + 1.  # somebody is there now
      self.lost = 0. if slow and found.get(self.side) is not None else self.lost + dt
      if self.lost > LOST_FOR or now - self.since > SHOWN_FOR:
        self.quiet = now + (QUIET if now - self.since > SHOWN_FOR else AFTER)
        self.side = None
      elif self.lost:
        return self.value
      else:
        return self._paint(places[self.side], found[self.side], self.side, 'offer')
    if self.slow < slow_for or now < self.quiet:
      return None
    side = next((side for side in SIDES if self.free[side] >= FREE_FOR), None)  # the left first
    if side is None:
      return None
    self.side, self.since, self.lost = side, now, 0.
    return self._paint(places[side], found[side], side, 'offer')


def suggestion_text(value, auto=False):
  """(title, what to do) in English, auto: with AutoLaneChange on a motorway, None while there is nothing to say. The words of the lane change itself come from elsewhere."""
  if value is None or value['phase'] != 'offer':
    return None
  if auto:
    return 'Room on the left' if value['side'] == 'left' else 'Room on the right', 'Changes lanes by itself, the lever stops it'
  return ('Room on the left', 'Check, then signal left') if value['side'] == 'left' else ('Room on the right', 'Check, then signal right')


class SlotView:
  """The place as it is drawn: it fades in and out and glides."""
  def __init__(self):
    self.value, self.level = None, 0.

  def update(self, value, dt):
    same = value is not None and self.value is not None and value['side'] == self.value['side'] and self.level > 0
    if value is not None:
      if same:
        k = 1 - exp(-dt / .3)
        value = {**value, **{key: self.value[key] + (value[key] - self.value[key]) * k for key in ('ahead', 'right', 'heading')}}
      elif self.level > 0:
        value = None  # first the other side goes
    self.level = min(1., self.level + dt / .3) if value is not None else max(0., self.level - dt / .3)
    self.value = value if value is not None else self.value if self.level > 0 else None
    return self.value


def senses_rear(CP):
  """Whether the car can tell that the lane beside is free next to us and behind."""
  return bool(CP is not None and getattr(CP, 'enableBsm', False))
