"""One recorded minute around a takeover for the fixed tests, written anew with only the numbers that tools/fixed_tests reads.

Everything is copied by name. The car state alone has a GPS position, the date and free text in it, so a new field stays out until it is
listed here. No position, route, date, VIN, dongle ID, CAN frame, log text or picture is in the result, and its clock begins at one second.
"""
import io
import re
import struct

CAR_STATE = """vEgo aEgo vEgoRaw vCruise yawRate standstill canValid canTimeout gasPressed brakePressed brake regenBraking steeringAngleDeg steeringAngleOffsetDeg
  steeringRateDeg steeringTorque steeringTorqueEps steeringPressed steerFaultTemporary steerFaultPermanent latEnabled gearShifter leftBlinker rightBlinker
  leftBlindspot rightBlindspot leftBlindspotOem rightBlindspotOem leftLaneLine rightLaneLine leftLatDist rightLatDist trailerConnected blinkerLever blinkerLamp
  leftBlinkerStalkCount rightBlinkerStalkCount turnSignalDriverValid turnSignalDriverDirection laneLineInfoMonoTime""".split()
CAR_CONTROL = "enabled latActive longActive leftBlinker rightBlinker angularVelocity".split()
ACTUATORS = "torque curvature steeringAngleDeg accel".split()
CONTROLS = "curvature desiredCurvature".split()
PARAMETERS = "roll angleOffsetDeg angleOffsetAverageDeg steerRatio stiffnessFactor valid".split()
MODEL = "frameId frameAge frameDropPerc position orientation velocity orientationRate acceleration laneLines laneLineProbs laneLineStds roadEdges roadEdgeStds".split()
META = "desireState desirePrediction laneChangeState laneChangeDirection laneChangeBlinkerHold leverTurn".split()
RADAR = "leadOne leadTwo leadLeft leadRight leadsCenter leadsLeft leadsRight".split()
NAVIGATION = "xTurnInfo xDistToTurn carrotCmdIndex".split()
CAR_PARAMS = """brand carFingerprint flags alternativeExperience mass wheelbase centerToFront steerRatio steerRatioRear rotationalInertia tireStiffnessFactor tireStiffnessFront
  tireStiffnessRear lateralTuning steerActuatorDelay steerLimitTimer steerControlType minSteerSpeed openpilotLongitudinalControl pcmCruise dashcamOnly passive
  radarUnavailable safetyConfigs""".split()
SETTINGS = frozenset("""NNFF NNFFLite LateralTorqueCustom LateralTorqueKpV LateralTorqueKiV LateralTorqueKf LateralTorqueKd LateralTorqueFriction LateralTorqueAccelFactor
  LowSpeedSteerReserve KiaTaco2Torque SteerSpeedBands CustomSteerMax Ev6AngleServo HkgPhase1Assist SteerActuatorDelay KiaTurnInAssist AutoBlinkerControl BlinkerLatchedTurn
  LaneChangeBsd LaneChangeDelay LaneChangeLeverWait LaneChangeNeedTorque LaneChangeRearGuard LaneLineCheck LowSpeedRadarGuard ManualLaneChangeIndicator ManualTurnIndicator
  ModelDesireIndicator ModelPathIndicator RoadEdgeLaneChange SunnyLaneTurn SunnyLaneTurnKph""".split())
KINDS = frozenset(("initData", "carParams", "carState", "carControl", "controlsState", "liveParameters", "modelV2", "radarState", "carrotMan"))
MAX_SOURCE, MAX_FRAME, MAX_CLIP = 512 * 1024 * 1024, 32 * 1024 * 1024, 16 * 1024 * 1024
SECOND = 1_000_000_000


def frames(stream):
  """Cap'n Proto messages one by one, so that a minute never has to fit into memory."""
  used = 0
  while head := stream.read(4):
    if len(head) != 4:
      return  # the last message of a drive that lost power
    count = struct.unpack("<I", head)[0] + 1
    if count > 512:
      raise ValueError("invalid recording")
    table = stream.read((count + (count % 2 == 0)) * 4)
    if len(table) != (count + (count % 2 == 0)) * 4:
      return
    size = sum(struct.unpack_from(f"<{count}I", table)) * 8
    used += size
    if size > MAX_FRAME or used > MAX_SOURCE:
      raise ValueError("invalid recording")
    data = stream.read(size)
    if len(data) != size:
      return
    yield head + table + data


def copy(names, source, target):
  for name in names:
    try:
      setattr(target, name, getattr(source, name))
    except AttributeError:  # a field that this version does not have
      pass


def project(source, target):
  """Copies what may leave the car. False: not needed."""
  kind = source.which()
  if kind not in KINDS:
    return False
  old, new = getattr(source, kind), target.init(kind)
  if kind == "initData":
    if re.fullmatch(r"[0-9a-f]{40}", old.gitCommit):
      new.gitCommit = old.gitCommit
    kept = [(e.key, bytes(e.value)) for e in old.params.entries if e.key in SETTINGS and re.fullmatch(rb"-?\d{1,9}(\.\d{1,9})?", bytes(e.value))]
    entries = new.init("params").init("entries", len(kept))
    for entry, (key, value) in zip(entries, kept, strict=True):
      entry.key, entry.value = key, value
  elif kind == "carState":
    copy(CAR_STATE, old, new)
  elif kind == "carControl":
    copy(CAR_CONTROL, old, new)
    copy(ACTUATORS, old.actuators, new.init("actuators"))
    direction = list(old.orientationNED)
    if len(direction) == 3:
      new.orientationNED = [direction[0], direction[1], 0.]  # without the compass
  elif kind == "controlsState":
    copy(CONTROLS, old, new)
  elif kind == "liveParameters":
    copy(PARAMETERS, old, new)
  elif kind == "modelV2":
    copy(MODEL, old, new)
    copy(META, old.meta, new.init("meta"))
  elif kind == "radarState":
    copy(RADAR, old, new)
  elif kind == "carrotMan":
    copy(NAVIGATION, old, new)
    if re.fullmatch(r"(atc |fork |turn )?(none|straight|left|right)( prepare| now)?|", old.atcType):
      new.atcType = old.atcType
    if old.carrotCmd == "LANECHANGE" and old.carrotArg in ("LEFT", "RIGHT"):
      new.carrotCmd, new.carrotArg = old.carrotCmd, old.carrotArg
  elif kind == "carParams":
    copy(CAR_PARAMS, old, new)
  return True


def write(source, output, schema, compressor, stopped=lambda: False):
  """source, output: binary streams of the recording and of the clip. Raises ValueError if it cannot be used."""
  start, found = None, set()
  with compressor.stream_writer(output, closefd=False) as packed:
    for frame in frames(source):
      if stopped():
        raise InterruptedError
      with schema.Event.from_bytes(frame) as event:
        if event.which() not in KINDS:
          continue
        if start is None and event.which() == "carState":
          start = event.logMonoTime
        clean = schema.Event.new_message(logMonoTime=max(SECOND, event.logMonoTime - (start or event.logMonoTime) + SECOND), valid=event.valid)
        if project(event, clean):
          found.add(event.which())
          packed.write(clean.to_bytes())
      if output.tell() > MAX_CLIP:
        raise ValueError("clip too large")
  if not {"carState", "carControl", "modelV2", "initData"} <= found:
    raise ValueError("incomplete recording")


def make(path, output, stopped=lambda: False):
  import zstandard
  from openpilot.cereal import log
  with open(path, "rb") as raw:
    with zstandard.ZstdDecompressor(max_window_size=2**27).stream_reader(raw) as reader, io.BufferedReader(reader, 2**20) as source:
      write(source, output, log, zstandard.ZstdCompressor(level=6), stopped)
