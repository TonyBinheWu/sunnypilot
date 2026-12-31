"""Collision warning from what the car really does. Advisory only: no radar selection, target or actuator is changed.

The warning of the planner assumes that its own request is followed at once, and the one of the driving model waits for a brake of 5 m/s^2 to be
likely. Behind a vehicle that stops hard neither may speak while the car still slows down far less than requested. Here the measured speed,
deceleration and lead decide: how hard does the driver have to brake, once they have reacted?

With the speed control off and the steering still assisting, a driver may believe that the car also brakes. An earlier reminder tells
that it does not (OFF_NEEDED).
"""
import math

REACTION = .8        # s until the driver's brake works
MARGIN = 1.0         # m left behind the lead
NEEDED = 4.0         # m/s^2, the most the software requests: beyond this it cannot stop by itself
HARDEST_LEAD = -7.0  # m/s^2
OFF_NEEDED, OFF_REPEAT = 1.5, 10.  # with the speed control off: m/s^2 and s between two reminders
CONFIRM = .15        # s
REPEAT = 4.          # s between two warnings
MIN_SPEED = 15 / 3.6
MIN_CLOSING = 1.5    # m/s
SEEN = .5            # probability of the lead the camera sees
CAMERA_AHEAD = 1.52  # m from the camera to the front bumper


def required_deceleration(v_ego, a_ego, distance, v_lead, a_lead):
  """m/s^2 (positive) that avoids the contact when it starts REACTION seconds from now, inf if it is too late by then."""
  a_lead = min(0., max(HARDEST_LEAD, a_lead))
  a_ego = min(0., a_ego)
  v_lead = max(0., v_lead)
  # Both go on as they are until the driver brakes
  reaction = REACTION if a_ego == 0. else min(REACTION, v_ego / -a_ego)
  ego_then = v_ego + a_ego * reaction
  ego_way = v_ego * reaction + a_ego * reaction ** 2 / 2
  if ego_then <= .3:
    return 0. if distance > ego_way else math.inf
  lead_time = REACTION if a_lead == 0. else min(REACTION, v_lead / -a_lead)
  lead_then = v_lead + a_lead * lead_time
  gap = distance + v_lead * lead_time + a_lead * lead_time ** 2 / 2 - ego_way - MARGIN
  if gap <= .1:
    return math.inf if ego_then > lead_then else 0.
  if a_lead < -.5:
    # The lead comes to a stop: we have to stop behind that place
    to_stop = ego_then ** 2 / (2 * (gap + lead_then ** 2 / (-2 * a_lead)))
    # Unless we are slower before it stands
    if ego_then / max(to_stop, 1e-3) >= lead_then / -a_lead:
      return to_stop
  closing = max(0., ego_then - lead_then)
  return closing ** 2 / (2 * gap) - min(0., a_lead)


class LateBrakingWarning:
  def __init__(self, threshold=NEEDED, repeat=REPEAT):
    self.threshold, self.repeat = threshold, repeat
    self.since = None
    self.last = -math.inf
    self.radar_time = self.lead = None
    self.needed = 0.

  def update_live(self, now, cs, sm, enabled):
    """Once for every radarState."""
    fresh = all(sm.valid[s] and 0 <= now - sm.logMonoTime[s] * 1e-9 <= .25 for s in ('radarState', 'modelV2'))
    if not (enabled and fresh and cs.canValid and not cs.brakePressed and not cs.gasPressed):
      self.update(now, 0., 0., None)
      return False
    stamp = sm.logMonoTime['radarState'] * 1e-9
    if stamp == self.radar_time:
      return False
    self.radar_time = stamp
    lead, camera = sm['radarState'].leadOne, next(iter(sm['modelV2'].leadsV3), None)
    seen = camera.x[0] - CAMERA_AHEAD if camera is not None and camera.prob > SEEN and len(camera.x) else None
    return self.update(stamp, cs.vEgo, cs.aEgo, (lead.dRel, lead.vLead, lead.aLeadK, seen) if lead.status and seen is not None else None)

  def update(self, now, v_ego, a_ego, lead):
    """lead: (distance, speed, acceleration, distance the camera sees) or None. Returns whether to warn."""
    self.needed = 0.
    values = (now, v_ego, a_ego, *(lead or ()))
    if lead is None or not all(math.isfinite(v) for v in values):
      self.since = self.lead = None
      return False
    distance, v_lead, a_lead, seen = lead
    before, self.lead = self.lead, (now, distance)
    # Another vehicle or a jump of the measurement starts anew
    same = before is not None and 0 < now - before[0] <= .3 and abs(distance - before[1] - (v_lead - v_ego) * (now - before[0])) < 2.
    # The radar alone may report a manhole cover or a bridge: the camera has to see a vehicle there
    if (not same or not 0 < distance or seen > 1.35 * distance + 2. or v_ego < MIN_SPEED or v_ego - v_lead < MIN_CLOSING):
      self.since = None
      return False
    self.needed = required_deceleration(v_ego, a_ego, distance, v_lead, a_lead)
    if self.needed < self.threshold:
      self.since = None
      return False
    self.since = now if self.since is None else self.since
    if now - self.since < CONFIRM or now - self.last < self.repeat:
      return False
    self.last = now
    return True
