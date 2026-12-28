"""The set speed on an open highway. The model keeps the speed it drives at and may never return to the one the driver set.

Only its indifference is overruled. Every wish to slow down, a stop, a curve or a lead that comes closer ends this at once.
"""
import math

from openpilot.common.constants import CV
from openpilot.selfdrive.controls.lib.upstream_mpc.long_mpc import STOP_DISTANCE

MIN_SPEED = 70. * CV.KPH_TO_MS
MIN_LIMIT = 90            # km/h posted. Lower ones are no highway
CALM_ENTER, CALM_EXIT = -.15, -.25  # m/s² the model asks for
CALM_TIME = 2.            # s before the set speed counts
MAX_ACCEL = .4            # m/s²
MAX_LAT_ACCEL = 1.5
SLOWER = 2.               # m/s, a predicted loss of speed that is a wish to slow down
ROAD_AGE = 2_000_000_000  # ns
LATER = 150_000_000       # ns, the road is often reported just after the model


class HighwayHold:
  def __init__(self, dt):
    self.dt, self.calm = dt, 0.

  def reset(self):
    self.calm = 0.

  def ceiling(self, sm, v_cruise):
    """m/s that may be reached: what the cluster shows as the set speed and never above the posted limit. None without a highway."""
    if not sm.all_checks(['carrotMan']) or not -LATER <= sm.logMonoTime['modelV2'] - sm.logMonoTime['carrotMan'] < ROAD_AGE:
      return None
    limit = getattr(sm['carrotMan'], 'nRoadLimitSpeed', 0)
    if not MIN_LIMIT <= limit <= 130:
      return None
    ratio = getattr(sm['carState'], 'vCluRatio', 1.)
    return min(v_cruise * (ratio if .8 < ratio < 1. else 1.), limit * CV.KPH_TO_MS)

  def _open(self, sm, leads, curve, t_follow):
    cs, model = sm['carState'], sm['modelV2']
    v, action, predicted = cs.vEgo, model.action, model.meta.disengagePredictions
    if v < MIN_SPEED or curve < 0. or action.shouldStop or cs.gasPressed or cs.brakePressed:
      return False
    if action.desiredAcceleration < (CALM_EXIT if self.calm >= CALM_TIME else CALM_ENTER) or model.velocity.x[-1] < v - SLOWER:
      return False
    if not (predicted.gasPressProbs[1] > .6 and len(predicted.brakePressProbs) > 1 and predicted.brakePressProbs[1] < .1):
      return False
    if any(abs(speed * yaw) > MAX_LAT_ACCEL for speed, yaw in zip(model.velocity.x, model.orientationRate.z, strict=False)):
      return False
    if leads.leadCutInRisk.status:
      return False
    return all(not lead.status or lead.vRel > -.5 and lead.aLeadK > -.5 and lead.dRel > STOP_DISTANCE + (t_follow + .5) * v
               for lead in (leads.leadOne, leads.leadTwo))

  def update(self, sm, leads, curve, t_follow, v_cruise, active):
    """The acceleration to return to the set speed, None while the model decides alone."""
    ceiling = self.ceiling(sm, v_cruise) if active else None
    if ceiling is None or not self._open(sm, leads, curve, t_follow):
      self.reset()
      return None
    self.calm = min(CALM_TIME, self.calm + self.dt)
    missing = ceiling - sm['carState'].vEgo
    if self.calm < CALM_TIME or not math.isfinite(missing) or missing <= 0.:
      return None
    return min(MAX_ACCEL, .3 * missing)
