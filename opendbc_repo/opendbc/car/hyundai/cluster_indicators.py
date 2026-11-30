import math


def sorento_road_limit_kph(sm, now):
  """Prefer the selected route, or a connected phone's road sign when guidance is idle."""
  def recent(service):
    stamp = sm.logMonoTime[service]
    return sm.alive[service] and stamp > 0 and 0 <= now - stamp < 2_000_000_000

  if not recent("navInstructionCarrot"):
    return 0
  nav = sm["navInstructionCarrot"]
  source = str(nav.carrotSource)
  if sm.valid["navInstructionCarrot"]:
    if nav.carrotSourceMonoTime <= 0 or not 0 <= now - nav.carrotSourceMonoTime < 2_000_000_000:
      return 0
    if source == "native":
      kph = nav.speedLimit * 3.6
      return round(kph) if math.isfinite(kph) and 1 <= kph <= 200.001 else 0
    if source != "external":
      return 0
  elif source != "unknown" or nav.carrotSourceMonoTime != 0:
    # An invalid named route is not an idle selector heartbeat.
    return 0
  if sm.valid["carrotNavi"] and recent("carrotNavi"):
    data = sm["carrotNavi"]
    speed = data.speed
    stamp = speed.meta.receivedMonoTimeNanos
    if (data.schemaVersion == 1 and data.connected and data.sessionId and speed.meta.present
        and stamp > 0 and 0 <= now - stamp < 2_000_000_000 and speed.roadLimitValid
        and 0 < speed.roadLimitKph <= 200 and speed.roadLimitKph % 10 == 0):
      return speed.roadLimitKph
  return 0


def executing_indicators(sm, cs, cc, now, panda_index=0, *, pcm_cruise=True):
  """EV6 HDA2 cluster animation direction and navigation feedback for the current apply tick."""
  def fresh(service, age):
    stamp = sm.logMonoTime[service]
    return sm.valid[service] and sm.alive[service] and stamp > 0 and 0 <= now - stamp <= age

  if (not cc.enabled or not cs.canValid or cs.canTimeout or str(cs.gearShifter) != "drive" or
      cs.cruiseCancelState or not math.isfinite(cs.vEgo) or cs.vEgo <= 0. or cs.brakePressed or cs.gasPressed or
      cs.parkingBrake or cs.brakeHoldActive or cs.espActive or cs.stockAeb or cs.stockFcw or
      not fresh("carControl", 150_000_000) or not fresh("pandaStates", 500_000_000) or panda_index >= len(sm["pandaStates"])):
    return 0, False
  # controlsd cancels stock cruise throughout a non-PCM engagement. The
  # driver's cancellation is reported separately by CS.cruiseCancelState.
  if cc.cruiseControl.cancel and (pcm_cruise or not cs.cruiseState.enabled):
    return 0, False
  panda = sm["pandaStates"][panda_index]
  if not panda.controlsAllowed or panda.safetyRxChecksInvalid or str(panda.safetyModel) != "hyundaiCanfd":
    return 0, False

  direction = 0
  model = sm["modelV2"]
  if (cc.latActive and not (cs.steeringPressed or cs.steerFaultTemporary or cs.steerFaultPermanent or cs.trailerConnected)
      and not (cs.leftBlinker and cs.rightBlinker)
      and fresh("modelV2", 250_000_000) and model.timestampEof > 0 and 0 <= now - model.timestampEof <= 250_000_000
      and str(model.meta.laneChangeState) in ("laneChangeStarting", "laneChangeFinishing")):
    side = str(model.meta.laneChangeDirection)
    if side == "left" and not cs.leftBlindspot:
      direction = 3
    elif side == "right" and not cs.rightBlindspot:
      direction = 4

  plan = sm["longitudinalPlan"]
  nav_active = (cc.longActive and str(cc.actuators.longControlState) == "pid"
                and not (cc.cruiseControl.cancel or cc.cruiseControl.override or cs.accFaulted)
                and fresh("longitudinalPlan", 250_000_000) and plan.modelMonoTime > 0 and 0 <= now - plan.modelMonoTime <= 250_000_000
                and str(plan.longitudinalPlanSource) == "cruise" and not (plan.fcw or plan.shouldStop)
                and plan.speedConstraint in ("mapCurve", "speedLimit", "carrot/route"))
  return direction, nav_active
