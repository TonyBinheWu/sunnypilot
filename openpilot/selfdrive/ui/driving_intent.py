"""Read-only driving display data shared by the device and the cockpit."""

from math import inf, isfinite
from struct import pack, unpack

from opendbc.car.hyundai.rear_scan import SURROUND_X, is_rear_display, is_surround
from opendbc.car.moving_contacts import Movers, ground_speed, turn_rate
from openpilot.common.forced_offroad import fresh
from openpilot.common.lane_change_notice import TITLES, direction_name, notice_state
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET


SERVICES = ('carState', 'carControl', 'selfdriveState', 'modelV2', 'longitudinalPlan',
            'navInstructionCarrot', 'navInstruction', 'carrotNavi', 'liveTracks')

SPEED_REASONS = {
  'lead0': 'Following traffic', 'lead1': 'Following traffic', 'lead2': 'Following traffic',
  'visionLead': 'Following a camera lead', 'closingLead': 'Approaching slower traffic',
  'cutIn': 'Vehicle cutting in', 'openingLead': 'Gap opening, resuming cruise',
  'junctionClear': 'Keeping the junction clear', 'motorcycles': 'Letting motorcycles go first', 'exitQueue': 'Slowing for the exit queue',
  'busLeaves': 'Slowing for a bus that leaves its stop',
  'mergeGap': 'Slowing for a gap to merge', 'mapCurve': 'Map curve speed', 'hkgCurve': 'Curve speed limit', 'e2eCurve': 'Model slowing for a curve',
  'speedLimit': 'Road speed limit', 'modelCoast': 'Model requests coasting', 'e2e': 'Model speed plan',
  'accComfort': 'Cruise acceleration limited', 'cruiseRamp': 'Gradual cruise acceleration',
  'softHold': 'Standstill hold', 'stopPlan': 'Planned stop', 'forceDecel': 'System requests deceleration',
  'signalHold': 'Waiting at signal', 'signalPrepare': 'Slowing for signal', 'nearRadar': 'Close radar target',
  'mpc': 'Longitudinal planner limiting speed',
  'collisionWarning': 'Forward collision warning', 'driverOverride': 'Driver pedal input',
  'carrot/road': 'Road speed limit', 'carrot/hda': 'Vehicle speed limit', 'carrot/vturn': 'Curve speed limit',
  'carrot/atc': 'Upcoming turn', 'carrot/atc2': 'Upcoming turn', 'carrot/route': 'Navigation speed plan',
  'carrot/cam': 'Speed camera', 'carrot/section': 'Section speed limit', 'carrot/hda_section': 'Section speed limit',
  'carrot/school': 'School zone', 'carrot/bump': 'Speed bump', 'carrot/hda_bump': 'Speed bump',
  'carrot/police': 'Road warning',
}
NAV_DIRECTIONS = {
  'left': 'Navigation: turn left', 'right': 'Navigation: turn right', 'slight left': 'Navigation: keep left',
  'slight right': 'Navigation: keep right', 'sharp left': 'Navigation: sharp left', 'sharp right': 'Navigation: sharp right',
  'straight': 'Navigation: continue straight', 'uturn': 'Navigation: U-turn',
}


def _navigation(instruction, now):
  if instruction is None:
    return None
  stamp = instruction.carrotSourceMonoTime
  if stamp and not 0 <= now - stamp / 1e9 < 2:
    return None
  kind, modifier = instruction.maneuverType, instruction.maneuverModifier
  if kind not in ('turn', 'continue', 'new name', 'end of road', 'fork', 'on ramp', 'off ramp', 'merge',
                  'roundabout', 'rotary', 'exit roundabout', 'exit rotary', 'arrive') or not instruction.distanceRemaining > 0:
    return None
  label = NAV_DIRECTIONS.get(modifier)
  if kind in ('fork', 'off ramp', 'on ramp', 'merge') and modifier in ('left', 'right'):
    label = NAV_DIRECTIONS['slight ' + modifier]
  if kind == 'off ramp' and modifier in ('left', 'slight left', 'right', 'slight right'):
    label = 'Navigation: take left exit' if modifier.endswith('left') else 'Navigation: take right exit'
  if kind in ('roundabout', 'rotary'):
    label = 'Navigation: roundabout'
  if kind == 'arrive':
    label = 'Navigation: approaching destination'
  distance = instruction.maneuverDistance
  return (label, round(distance)) if label and 0 <= distance < 100000 else None


def turn_near(sm, now, meters=600.):
  """The route turns off soon, no time for another lane."""
  value = _navigation(sm['navInstructionCarrot'], now) if fresh(sm, 'navInstructionCarrot', 2, now) else None
  return value is not None and value[0] != 'Navigation: continue straight' and value[1] < meters


def _road_limit(navi, selected, native, now):
  # The aggregate carrotMan limit starts at 30 before any provider reports a sign.
  current = selected is not None and 0 < selected.carrotSourceMonoTime and 0 <= now - selected.carrotSourceMonoTime / 1e9 < 2
  if current and str(selected.carrotSource) == 'native':
    native = selected
  external = current and str(selected.carrotSource) == 'external'
  if (external or native is None) and navi is not None and navi.schemaVersion == 1 and navi.connected and navi.sessionId:
    speed = navi.speed
    if (speed.meta.present and speed.roadLimitValid and 0 < speed.roadLimitKph <= 200 and
        speed.meta.receivedMonoTimeNanos > 0 and 0 <= now - speed.meta.receivedMonoTimeNanos / 1e9 < 2):
      return speed.roadLimitKph
  if not external and native is not None and 0 < native.speedLimit * 3.6 <= 200.001:
    return round(native.speedLimit * 3.6)
  return None


# Why a lane change waits (modelV2.meta.laneChangeHold), left and right
HOLD_WORDS = {
  'coming': ('Vehicle coming up on the left', 'Vehicle coming up on the right'),
  'beside': ('Waiting for traffic on the left', 'Waiting for traffic on the right'),
  'solid': ('Solid line on the left', 'Solid line on the right'),
  'double': ('Double line on the left', 'Double line on the right'),
  'yellow': ('Yellow line on the left', 'Yellow line on the right'),
  'unclear': ('Line on the left not clear', 'Line on the right not clear'),
  'narrow': ('Too narrow on the left', 'Too narrow on the right'),
  'recent': ('Blind spot on the left just had a vehicle', 'Blind spot on the right just had a vehicle'),
  'push': ('Free, nudge the wheel to the left', 'Free, nudge the wheel to the right'),
  'slow': ('Too slow to change left', 'Too slow to change right'),
}
EXPIRED = 'No gap in time, lane change given up'
NO_CHANGE = ('slow', 'expired')  # told although no lane change waits
WAITS = 4.  # s that one tap of the lever asks for, lever.LEVER_REQUEST_WAIT_S


def _hold_detail(meta, lane):
  """(words, number) that go with HOLD_WORDS, the number may be None."""
  why = str(getattr(meta, 'laneChangeHold', '')) if meta is not None else ''
  if why == 'expired' and lane == EXPIRED:
    return 'Signal again when there is room', None
  if not lane or why not in HOLD_WORDS or lane not in HOLD_WORDS[why]:
    return None
  seconds = getattr(meta, 'laneChangeHoldSeconds', 0.)
  if why == 'coming':
    return ('Here in about {} s', max(1, round(seconds))) if seconds < 15 else ('Too close to change', None)
  if why == 'narrow' and (width := getattr(meta, 'laneChangeHoldWidth', 0.)) > .5:
    return 'About {} m, 2.5 m are needed', f'{width:.1f}'
  if why == 'recent':
    return 'Waits {} s more', max(1, round(seconds))
  if why == 'push':
    return 'Your setting: the lane changes after a nudge', None
  if why == 'slow':
    return 'Possible from 30 km/h', None
  return None if why == 'beside' else ('Waits, not changing lanes', None)


def _lane_wait(meta, lane):
  """(s left, part of it) until a tap of the lever is given up, None when nothing waits for that."""
  left = getattr(meta, 'laneChangeWaitLeft', 0.) if meta is not None else 0.
  if not lane or left <= 0 or str(meta.laneChangeState) != 'preLaneChange' or getattr(meta, 'laneChangeHold', '') not in HOLD_WORDS:
    return None
  return [round(left, 1), round(min(1., left / WAITS), 2)]


def _lane(meta, car, control, event):
  if meta is None or car is None or control is None or not control.latActive or str(car.gearShifter) != 'drive':
    return ''
  phase = str(meta.laneChangeState)
  if phase == 'off' and not car.steeringPressed and car.vEgo >= 30 / 3.6:
    notice = notice_state(meta)
    if notice and notice[0] == 'forecast':
      return TITLES[notice]
  if phase == 'off' and (told := str(getattr(meta, 'laneChangeHold', ''))) in NO_CHANGE:
    if told == 'expired':
      return EXPIRED
    if car.leftBlinker != car.rightBlinker:
      return HOLD_WORDS['slow'][car.rightBlinker]
  side = direction_name(meta.laneChangeDirection)
  if not side:
    return ''
  if phase in ('laneChangeStarting', 'laneChangeFinishing'):
    return 'Changing lane left' if side == 'left' else 'Changing lane right'
  if phase == 'preLaneChange':
    if (why := str(getattr(meta, 'laneChangeHold', ''))) in HOLD_WORDS:
      return HOLD_WORDS[why][side == 'right']
    if meta.laneChangeTrafficBlocked or (event == 'laneChangeBlocked' and getattr(car, side + 'Blindspot')):
      return 'Waiting for traffic on the left' if side == 'left' else 'Waiting for traffic on the right'
    if meta.indicatorPrepareSource not in ('lane_waiting_driver', 'lane_completed', 'lane_cancelled', 'lane_unverified'):
      return 'Preparing to change left' if side == 'left' else 'Preparing to change right'
  return ''


def _speed_reason(plan, car, control):
  if plan is None:
    return 'Speed reason unavailable'
  source = plan.speedConstraint
  if source == 'stockLong' or plan.visionPlannerSetup == 'stock':
    return 'Factory cruise control' if car.cruiseState.enabled else 'Longitudinal assist inactive'
  if control is None:
    return 'Speed reason unavailable'
  if not control.longActive:
    return 'Longitudinal assist inactive'
  if source == 'cruise':
    return 'Accelerating to cruise limit' if plan.aTarget > 0 else 'Cruise speed plan'
  return SPEED_REASONS.get(source, 'Speed reason unavailable')


CLIPPED_CORNER_MAX_M = unpack('f', pack('f', .2))[0]  # dRel is published as Float32.


def corner_observations(data, now, *, sources=('corner235', 'corner180', 'corner430'), include_scans=True, vehicles=None):
  """Return positioned tracks and the sides observed without a longitudinal range.

  vehicles: only position these (source, track ID) and the vehicles behind, which are checked at the source.
  """
  if data is None or any(getattr(data.errors, name) for name in ('canError', 'wrongConfig', 'radarFault', 'radarUnavailableTemporary')):
    return (), (False, False)
  points = []
  left = right = False
  for point in data.displayPoints if data.hasDisplayData else data.points:
    source = str(point.radarSource)
    if not point.measured or source not in sources or (not include_scans and is_rear_display(point)):
      continue
    if source != 'corner430' and data.cornerScanMonoTime and not 0 <= now - data.cornerScanMonoTime / 1e9 < .5:
      continue
    d, y = point.dRel, -point.yRel  # radar left-positive to display right-positive
    if (SURROUND_X[0] if is_surround(point) else -26) <= d <= 110 and abs(y) <= (13 if d < 1 else 18) and (abs(y) > 1.2 or d < -1 or d >= 1):
      if source in ('corner180', 'corner235') and 0 <= d <= CLIPPED_CORNER_MAX_M:
        if data.cornerScanMonoTime:
          left |= y < 0
          right |= y > 0
      elif vehicles is None or (source, point.trackId) in vehicles or is_rear_display(point):
        points.append((d, y))
  return tuple(points), (left, right)


class CornerVehicles:
  """Corner radar tracks that have been seen driving, so that parked cars and guard rails are not drawn as vehicles. Display only."""

  def __init__(self):
    self.movers = Movers(gap=.6, memory=1.5)  # the web view asks only a few times per second

  def positions(self, data, car, now):
    keys = ()
    if data is not None and car is not None:
      turn = turn_rate(car.vEgo, car.steeringAngleDeg)
      # A source without a speed cannot be judged and stays as it is.
      targets = [((str(p.radarSource), p.trackId), ground_speed(p.vLead, p.yRel, turn) if isfinite(p.vLead) else inf)
                 for p in (data.displayPoints if data.hasDisplayData else data.points)
                 if p.measured and str(p.radarSource).startswith('corner') and not is_rear_display(p)]
      known = self.movers.update([t for t in targets if isfinite(t[1])], car.vEgo, now)
      keys = known | {key for key, speed in targets if not isfinite(speed)}
      # The car's own camera has seen it drive before it stopped
      keys |= {(str(p.radarSource), p.trackId) for p in (data.displayPoints if data.hasDisplayData else data.points)
               if p.measured and str(getattr(p, 'motion', '')) == 'stopped' and str(p.radarSource) == 'corner180'}
    return corner_observations(data, now, vehicles=keys)[0]


class RadarVehicles:
  """Front radar targets beside the path that have been seen driving. Poles, rails and parked cars reflect just as well. Display only.

  The leads are always drawn, and anything that the camera recognizes keeps its own class.
  """

  def __init__(self):
    self.movers = Movers(gap=.6, memory=1.5)

  def standing(self, radar, car, now, tracks=None):
    """Track IDs in the lists beside the leads that are not known as vehicles. tracks: liveTracks, some radars tell it themselves."""
    if radar is None or car is None:
      return frozenset()
    turn = turn_rate(car.vEgo, car.steeringAngleDeg)
    speeds = {lead.radarTrackId: ground_speed(lead.vLead, lead.yRel, turn)
              for group in (radar.leadsLeft, radar.leadsCenter, radar.leadsRight, (radar.leadOne, radar.leadTwo)) for lead in group
              if lead.status and lead.radar and lead.radarTrackId > 0 and isfinite(lead.vLead)}
    vehicles = self.movers.update(list(speeds.items()), car.vEgo, now)
    leads = {lead.radarTrackId for lead in (radar.leadOne, radar.leadTwo) if lead.status}
    if tracks is not None:
      leads |= {p.trackId for p in tracks.points if p.measured and str(p.radarSource) == 'frontRadar' and str(getattr(p, 'motion', '')) == 'ahead'}
    return frozenset(speeds.keys() - vehicles - leads)


def corner_points(data, now):
  return corner_observations(data, now)[0]


def parking_sectors(points, clipped_sides):
  observed = {side for side, present in zip(('left', 'right'), clipped_sides, strict=True) if present}
  for x, y in points:
    if not isfinite(x) or not isfinite(y) or x*x + y*y > 36 or (x == 0 and y == 0):
      continue
    if abs(y) > abs(x):
      observed.add('left' if y < 0 else 'right')
    else:
      observed.add('rear' if x < 0 else 'ahead')
  return tuple(side for side in ('ahead', 'left', 'right', 'rear') if side in observed)


def displayed_gap(sm, now, started_frame):
  """Published follow setting, never a per-frame Params lookup or a guessed level."""
  if fresh(sm, "selfdriveState", .5, now) and sm.recv_frame["selfdriveState"] >= started_frame:
    value = getattr(sm["selfdriveState"].personality, "raw", None)
    if value in (0, 1, 2, 3):
      return str(value + 1)
  return "—"


def driving_intent(sm, now, started_frame=None, *, scc_monitor=None):
  def sample(service, age=.5):
    if fresh(sm, service, age, now) and (started_frame is None or sm.recv_frame[service] >= started_frame):
      return sm[service]
    return None

  car, control, sd = sample('carState'), sample('carControl'), sample('selfdriveState')
  model, plan, instruction = sample('modelV2'), sample('longitudinalPlan'), sample('navInstructionCarrot', 2)
  if car is not None and (not car.canValid or car.canTimeout):
    car = None
  speed = ceiling = None
  if car is not None:
    speed_ms = car.vEgoCluster if car.vEgoCluster > 0 else car.vEgo
    if isfinite(speed_ms) and (speed_ms >= 0 or car.standstill):
      speed = max(0., speed_ms) * 3.6
    if 0 < car.vCruise < V_CRUISE_UNSET:
      ceiling = min(car.vCruise, V_CRUISE_MAX) if plan and plan.plannerProfile in (
        'carrot', 'upstream', 'visionE2e', 'sunny', 'sunnyRelease', 'sunnyVision', 'formosa10') else car.vCruise
  lane = reason = ''
  detail = None
  scc_cue = ''
  if scc_monitor is not None:
    tracks = sample('liveTracks', .25)
    observations = ('carState', 'carControl', 'modelV2', 'liveTracks')
    stamps = [sm.logMonoTime[key] / 1e9 for key in observations if sample(key, .25) is not None]
    if len(stamps) != len(observations) or max(stamps) - min(stamps) > .15:
      tracks = None
    scc_cue = scc_monitor.update(car, control, plan, model, tracks, min(stamps, default=now))
  navigation = None
  # Keep critical/unrelated warnings in the foreground. Ordinary lane-change events can coexist with their direction.
  event = sd.alertType.split('/')[0] if sd is not None else ''
  if sd is not None and str(sd.alertStatus) != 'critical' and (str(sd.alertSize) == 'none' or
      event in ('preLaneChangeLeft', 'preLaneChangeRight', 'laneChangeBlocked', 'laneChange')):
    navigation = _navigation(instruction, now)
    lane = _lane(model.meta if model else None, car, control, event)
    detail = _hold_detail(model.meta if model else None, lane)
    if speed is not None and str(car.gearShifter) == 'drive':
      if scc_cue:
        reason = scc_cue
      elif (car.standstill and car.brakeHoldActive and control is not None and
          not control.enabled and not control.longActive and not car.cruiseState.enabled):
        reason = 'Auto Hold active · Cruise off'
      elif ceiling is not None and round(speed) < round(ceiling):
        reason = _speed_reason(plan, car, control)
  camera_limit = getattr(plan, 'cameraLimitKph', 0) if plan and plan.plannerProfile == 'formosa10' else 0
  limit = camera_limit or _road_limit(sample('carrotNavi', 2), instruction, sample('navInstruction', 2), now)
  return {'speedKph': speed, 'cruiseKph': ceiling, 'limitKph': limit,
          'navigation': navigation, 'lane': lane, 'laneDetail': detail, 'laneWait': _lane_wait(model.meta if model else None, lane),
          'laneAct': lane in HOLD_WORDS['push'], 'reason': reason}
