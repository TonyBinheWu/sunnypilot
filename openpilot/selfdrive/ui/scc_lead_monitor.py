"""Read-only camera vs. stock SCC comparison. Never supplies a control target."""
from math import isfinite

from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA


MISMATCH = 'SCC lead mismatch'
ACCELERATING = 'Accelerating · Check lead'
LOST = 'SCC lost lead · Accelerating'


def camera_lead(model):
  # Only the first hypothesis is a current lead. Compare with the curved model path,
  # not a fixed strip in camera space (the EV9 exit lead was 3.5 m off axis).
  if not model.leadsV3 or not model.velocity.x:
    return None
  lead = model.leadsV3[0]
  if not .75 <= lead.prob <= 1 or not (lead.x and lead.y and lead.v):
    return None
  x, y, rel = lead.x[0], lead.y[0], lead.v[0] - model.velocity.x[0]
  path = model.position
  if not (RADAR_TO_CAMERA < x <= 100 and isfinite(y) and isfinite(rel) and len(path.x) == len(path.y) >= 2):
    return None
  xs, ys = path.x, path.y
  for i in range(1, len(xs)):
    start, end = xs[i-1], xs[i]
    if not (isfinite(start) and isfinite(end) and start < end):
      break
    if start <= x <= end:
      center = ys[i-1] + (ys[i] - ys[i-1]) * (x - start) / (end - start)
      if abs(y - center) <= 1.25:
        return x - RADAR_TO_CAMERA, rel
      break
  return None


class SccLeadMonitor:
  def __init__(self):
    self.last_scc = self.previous = self.since = None

  def update(self, car, control, plan, model, tracks, stamp):
    if (car is None or control is None or plan is None or model is None or tracks is None
        or not car.canValid or car.canTimeout or str(car.gearShifter) != 'drive' or not car.vEgo > 0
        or not car.cruiseState.enabled or car.cruiseState.nonAdaptive or control.longActive
        or car.brakePressed or car.gasPressed or car.standstill
        or not (plan.speedConstraint == 'stockLong' or plan.visionPlannerSetup == 'stock')
        or any(getattr(tracks.errors, key) for key in ('canError', 'radarFault', 'wrongConfig', 'radarUnavailableTemporary'))):
      self.last_scc = self.previous = self.since = None
      return ''

    if self.previous is not None and not 0 <= stamp - self.previous <= .45:
      self.last_scc = self.since = None
    self.previous = stamp
    # An empty list is only meaningful on a recently confirmed SCC feed.
    # Corner returns, vision fallback and the fused lead cannot confirm SCC.
    scc = [p.dRel for p in tracks.points if str(p.radarSource) == 'scc' and p.measured and 0 < p.dRel < 150]
    if scc:
      self.last_scc = stamp
    if self.last_scc is None or stamp - self.last_scc > 6:
      self.since = None
      return ''
    lead = camera_lead(model)
    # A closer SCC target may be a different obstacle. Do not suggest it is safe to accelerate.
    if scc and (lead is None or min(scc) <= lead[0] + max(8., .25 * lead[0])):
      self.since = None
      return ''
    # An SCC dropout and actual acceleration in a bend are observable even
    # when the camera cannot confirm a lead. Do not claim to see one.
    lost = not scc and stamp - self.last_scc >= .5 and car.aEgo > .3 and abs(car.steeringAngleDeg) >= 8
    if lead is None:
      self.since = None
      return LOST if lost else ''
    if self.since is None:
      self.since = stamp
    if stamp - self.since < .2:
      return LOST if lost else ''
    distance, relative = lead
    if car.aEgo > .2 and relative < -1 and distance < 3 * car.vEgo:
      return ACCELERATING
    return MISMATCH
