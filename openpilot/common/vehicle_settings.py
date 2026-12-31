"""Settings of several vehicles on one device. They change by themselves when a saved vehicle is recognized at the start of a drive.

A vehicle is known by the CAN messages it sends, which works for a manually selected car too, and by its VIN when that was read. When the
answer is not clear nothing changes. The settings of the vehicle one leaves are saved first, so changes made on the road are kept.
"""
import ast
import hashlib
import json
import os
import re
import tempfile
import time
import uuid

from openpilot.common.params import UnknownKeyName
from openpilot.common.swaglog import cloudlog
from openpilot.common.vehicle_profile import BACKUP_PATH as BASIC_BACKUP

PATH = os.path.join(os.environ.get('CARROT_DATA_DIR', '/data/carrot'), 'state', 'vehicle_settings.json')
MAX_VEHICLES, MAX_NAME = 12, 40
ENOUGH = 40        # different messages needed for an opinion
SAME, OTHER = .92, .75  # share of common messages of one vehicle, and of clearly different ones
CLEARER = .03      # a saved vehicle has to fit this much better than the others

# What belongs to the car and how it is driven. Everything of the device itself stays: language, network, screen, models, keys,
# recording and driver monitoring.
KEYS = tuple("""
CarSelected3 CanfdHDA2 HyundaiCameraSCC IsLdwsCar CommaPedalEnabled EnableRadarTracks RadarTrackFlip EnableCornerRadar CanfdHdaFreeway AlphaLongitudinalEnabled
HyundaiCanfdClusterDirectTx HyundaiShowStockSigns KiaClusterSceneObjects SorentoHudThreeLane CanfdBlinkerKick Ev6NavSignal CanfdBlinkerKickMode
CanfdBlinkerControl DisableMinSteerSpeed SpeedFromPCM MaxAngleFrames MuteDoor MuteSeatbelt HapticFeedbackWhenSpeedCamera TeslaWakeOnCAN
TeslaAutoTurnSignals TeslaAutoSpeedLimit TeslaCanTrafficStop TeslaManualLaneSignals TeslaModelDesireSignals TeslaModelPathSignals
AlwaysLateral DisengageOnAccelerator ExperimentalMode LongitudinalPersonality LongitudinalPersonalityMax
PathOffset CameraYawTrimDeg LowSpeedRadarGuard HkgPhase1Assist KiaTurnInAssist Ev6AngleServo Ev6ServoLearning SteerActuatorDelay CenterToFrontRatio
CenterToFrontRatioEnabled LatSmoothSec LatSuspendAngleDeg CustomSR SteerRatioRate LaneChangeNeedTorque AutoBlinkerControl BlinkerLatchedTurn
LaneChangeLeverWait LaneChangeDelay LaneChangeBsd LaneChangeRearGuard OnnxBsdEnabled OnnxLaneThreshold OnnxLaneIntervalMs OnnxBsdThreshold OnnxBsdSmoothingMs
OnnxBsdIntervalMs LaneLineCheck NNFF NNFFLite LateralTorqueCustom LateralTorqueAccelFactor LateralTorqueFriction LateralTorqueKpV LateralTorqueKiV
LateralTorqueKf LateralTorqueKd CustomSteerMax SteerSpeedBands SteerSpeedBandValues KiaTaco2Torque LowSpeedSteerReserve CustomSteerDeltaUp
CustomSteerDeltaDown CustomSteerDeltaUpLC CustomSteerDeltaDownLC LatMpcPathCost LatMpcMotionCost LatMpcAccelCost LatMpcJerkCost
LatMpcSteeringRateCost LatMpcInputOffset UseLaneLineSpeed UseLaneLineCurveSpeed AdjustLaneOffset
CruiseOnDist AutoGasSyncSpeed AutoTurnControl ManualLaneChangeIndicator ManualTurnIndicator ModelDesireIndicator ModelPathIndicator
AutoTurnControlRightLaneChange AutoTurnControlSpeedTurn AutoTurnControlTurnEnd AutoTurnMapChange CruiseButtonMode CancelButtonMode LfaButtonMode
CruiseButtonTest1 CruiseButtonTest2 CruiseButtonTest3 CruiseSpeedUnit CruiseSpeedUnitBasic CruiseSpeed1 CruiseSpeed2 CruiseSpeed3 CruiseSpeed4
CruiseSpeed5 PaddleMode CruiseResLongPressStep CruiseButtonLongDelay AutoCruiseControl SoftHoldOnCancel AutoGasTokSpeed AutoGasCancelSpeed AutoEngage
SunnyAutoLongitudinal DynamicExperimentalControl SunnyCruisePlanner FormosaCameraLimit SunnyVisionCurve SunnyMapCurve SunnySpeedLimit
SunnyBlinkerPauseKph SunnyCruiseOnly SunnyLaneCenter SunnyLaneTurn SunnyLaneTurnKph
RoadEdgeLaneChange CruiseEcoControl CarrotCruiseDecel CruiseCoastingPercent CarrotCruiseAtcDecel
StopDistanceCarrot StoppingAccel MyDrivingMode MyDrivingModeAuto CruiseMaxVals0 CruiseMaxVals1 CruiseMaxVals2 CruiseMaxVals3 CruiseMaxVals4
CruiseMaxVals5 CruiseMaxVals6 VEgoStopping RadarLatFactor CruiseGapLevels TFollowGap1 TFollowGap2 TFollowGap3 TFollowGap4 LeadAccelResponse
LeadAccelResponseTF1 LeadAccelResponseTF2 LeadAccelResponseTF3 LeadAccelResponseTF4 DynamicTFollowLC TFollowDecelBoost SpeedTFFactor
AChangeCostStarting EVTable LongPitch
""".split())


class VehicleSettingsError(ValueError):
  """code is for the screens to translate."""
  def __init__(self, code):
    self.code = code
    super().__init__(code)


# ---- recognizing a vehicle ----

def messages(fingerprints):
  """Address and length of what the car sends, on whichever bus the harness puts it. Diagnostics are left out."""
  return frozenset((address, length) for bus in fingerprints.values() for address, length in bus.items()
                   if address < 0x10000 and not 0x700 <= address < 0x800)


def saved_messages(text):
  """The same from the FingerPrints parameter of the last drive."""
  try:
    value = ast.literal_eval(text or '{}')
    return messages(value) if isinstance(value, dict) else frozenset()
  except (ValueError, SyntaxError, TypeError, AttributeError, MemoryError, RecursionError):
    return frozenset()


def likeness(a, b):
  """(share of common messages, whether both are complete enough for the same car). A radar mode adds some, so the smaller set counts."""
  small, large = sorted((len(a), len(b)))
  return (len(a & b) / small, small > .5 * large) if small >= ENOUGH else (None, False)


def vin_mark(vin):
  """The VIN itself is not stored."""
  vin = str(vin or '')
  return hashlib.sha256(vin.encode()).hexdigest()[:24] if re.fullmatch(r'[A-HJ-NPR-Z0-9]{17}', vin) and set(vin) != {'0'} else ''


def recognize(vehicles, active, seen, vin='', platform=None):
  """(id of the vehicle, True for one not saved yet). (None, False) when it is not clear. platform: only if the car was recognized by itself."""
  mark = vin_mark(vin)
  if mark:
    exact = [v['id'] for v in vehicles if v['vin'] == mark]
    if len(exact) == 1:
      return exact[0], False
  if len(seen) < ENOUGH or not vehicles:
    return None, False
  scores = {v['id']: likeness(seen, frozenset(map(tuple, v['messages']))) for v in vehicles}
  # Two known but different VINs are two cars, however alike.
  different = {v['id'] for v in vehicles if mark and v['vin']}
  fitting = [v for v in vehicles if v['id'] not in different and scores[v['id']][1] and scores[v['id']][0] >= SAME
             and (not platform or v['platform'] in ('', platform))]
  if fitting:
    best = max(scores[v['id']][0] for v in fitting)
    fitting = [v['id'] for v in fitting if scores[v['id']][0] > best - CLEARER]
    # Twins without a VIN: stay with the present settings.
    return (fitting[0] if len(fitting) == 1 else active if active in fitting else None), False
  if platform and all(v['platform'] and v['platform'] != platform for v in vehicles):
    return None, True
  return None, all(v['id'] in different or (scores[v['id']][0] is not None and scores[v['id']][0] < OTHER) for v in vehicles)


# ---- the file ----

def clean(vehicle):
  try:
    result = {'id': str(vehicle['id']), 'name': str(vehicle['name'])[:MAX_NAME], 'platform': str(vehicle.get('platform') or ''),
              'vin': str(vehicle.get('vin') or ''), 'messages': sorted([int(a), int(b)] for a, b in vehicle['messages']),
              'values': {k: v for k, v in vehicle['values'].items() if k in KEYS}, 'new': bool(vehicle.get('new')), 'used': int(vehicle.get('used') or 0)}
    return result if result['id'] else None
  except (KeyError, TypeError, ValueError, AttributeError):
    return None


def read(path=None):
  try:
    with open(path or PATH, encoding='utf-8') as f:
      raw = json.load(f)
    vehicles = [v for v in map(clean, raw['vehicles']) if v][:MAX_VEHICLES]
  except (OSError, ValueError, KeyError, TypeError):
    return {'auto': True, 'active': None, 'switching': None, 'changed': None, 'vehicles': []}
  ids = {v['id'] for v in vehicles}
  changed = raw.get('changed')
  return {'auto': raw.get('auto') is not False, 'changed': changed if isinstance(changed, (int, float)) else None, 'vehicles': vehicles, **{k: raw.get(k) if raw.get(k) in ids else None for k in ('active', 'switching')}}


def write(state, path=None):
  path = path or PATH
  os.makedirs(os.path.dirname(path), exist_ok=True)
  fd, name = tempfile.mkstemp(prefix='.vehicles-', dir=os.path.dirname(path))
  try:
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
      json.dump(state, f, ensure_ascii=False)
      f.flush()
      os.fsync(f.fileno())
    os.replace(name, path)
  finally:
    if os.path.exists(name):
      os.unlink(name)


def find(state, ident):
  return next((v for v in state['vehicles'] if v['id'] == ident), None)


# ---- the settings ----

def plain(value):
  return value.decode(errors='replace') if isinstance(value, bytes) else value


def snapshot(params):
  values = {}
  for key in KEYS:
    try:
      value = plain(params.get(key))
    except UnknownKeyName:  # a staged update can briefly run with the previous registry
      continue
    if isinstance(value, (str, int, float, bool, list, dict)):
      values[key] = value
  return values


def put_values(params, values):
  """Missing ones, from a version that did not know them yet, take their default. One bad value does not stop the others."""
  for key in KEYS:
    try:
      value = values[key] if key in values else plain(params.get_default_value(key))
      if value is not None and plain(params.get(key)) != value:
        params.put(key, value)
      elif value is None and params.get(key) is not None:
        params.remove(key)
    except UnknownKeyName:
      pass
    except Exception:
      cloudlog.exception(f'vehicle settings: {key} not applied')


def switch(params, state, ident, path=None, now=None):
  """Save the vehicle one leaves, then load the other. An interrupted change is finished at the next start and never saved as settings."""
  target = find(state, ident)
  if target is None:
    raise VehicleSettingsError('vehicle_missing')
  leaving = find(state, state['active'])
  if leaving is not None and not state['switching']:
    leaving['values'] = snapshot(params)
  state['switching'] = ident
  write(state, path)
  put_values(params, target['values'])
  # What the limits for other brands put aside belongs to the vehicle just saved.
  try:
    os.unlink(BASIC_BACKUP)
  except OSError:
    pass
  target['used'] = int(time.time() if now is None else now)  # noqa: TID251 - shown as a date
  state.update(active=ident, switching=None)
  write(state, path)
  return target


def add(params, state, name, seen, platform='', vin='', *, values=None, new=False):
  if len(state['vehicles']) >= MAX_VEHICLES:
    raise VehicleSettingsError('vehicle_limit')
  vehicle = {'id': uuid.uuid4().hex[:12], 'name': (str(name or '').strip() or platform or 'New vehicle')[:MAX_NAME], 'platform': platform, 'vin': vin_mark(vin),
             'messages': sorted(map(list, seen)), 'values': snapshot(params) if values is None else values, 'new': new, 'used': 0}
  state['vehicles'].append(vehicle)
  return vehicle


# ---- what the screens can do, only in P or with the ignition off ----

def present_car(params):
  """(messages, platform, VIN) of the car recognized since the device was started, or None."""
  seen, raw = saved_messages(plain(params.get('FingerPrints'))), params.get('CarParamsPersistent')
  if len(seen) < ENOUGH or not raw:
    return None
  from openpilot.cereal import car
  with car.CarParams.from_bytes(raw) as cp:
    return None if cp.brand in ('', 'mock') else (seen, str(cp.carFingerprint), str(cp.carVin))


def summary(params, path=None):
  state, present = read(path), present_car(params)
  ident = recognize(state['vehicles'], state['active'], present[0], present[2])[0] if present else None
  return {'auto': state['auto'], 'active': state['active'], 'present': {'platform': present[1], 'saved': ident is not None} if present else None,
          'limit': MAX_VEHICLES, 'vehicles': [{k: v[k] for k in ('id', 'name', 'platform', 'new', 'used')} for v in state['vehicles']]}


def act(params, action, *, ident='', name='', on=False, path=None):
  """save, rename, load, remove or auto. The caller makes sure that the car is in P or off, and off for load.
  The start of a drive writes the same file, but is done with it before the gear is known."""
  state, name = read(path), ' '.join(name.split())[:MAX_NAME]
  if action in ('save', 'rename') and not name:
    raise VehicleSettingsError('name_required')
  if action == 'auto':
    state['auto'] = bool(on)
  elif action == 'save':
    present = present_car(params)
    if present is None:
      raise VehicleSettingsError('vehicle_unavailable')
    if recognize(state['vehicles'], state['active'], present[0], present[2])[0]:
      raise VehicleSettingsError('already_saved')
    state['active'] = add(params, state, name, *present)['id']
  else:
    vehicle = find(state, ident)
    if vehicle is None:
      raise VehicleSettingsError('vehicle_missing')
    if action == 'rename':
      vehicle.update(name=name, new=False)
    elif action == 'load':
      switch(params, state, ident, path)
      return
    elif action == 'remove':
      state['vehicles'].remove(vehicle)
      state['active'] = None if state['active'] == ident else state['active']
    else:
      raise VehicleSettingsError('invalid_selection')
  write(state, path)


def just_changed(path=None, now=None, seconds=45.):
  """(name, whether it is a new car) for a while after the start of a drive loaded other settings."""
  state = read(path)
  vehicle = find(state, state['active'])
  age = (time.monotonic() if now is None else now) - (state['changed'] if state['changed'] is not None else float('inf'))
  return (vehicle['name'], vehicle['new']) if vehicle and 0 <= age < seconds else None


# ---- the start of a drive ----

class StartOfDrive:
  """Used by car_helpers.get_car. Does nothing until a first vehicle is saved."""
  def __init__(self, params, path=None):
    self.params, self.path = params, path
    self.state = read(path)
    self.changed = False

  def seen(self, fingerprints, vin, platform):
    """After the CAN messages were read and before any setting is. platform is None for a manual selection. True when the settings changed."""
    state = self.state
    if not state['auto'] or not state['vehicles']:
      return False
    try:
      seen = messages(fingerprints)
      ident, new = recognize(state['vehicles'], state['active'], seen, vin, platform)
      cloudlog.event('vehicle settings', vehicle=ident, new=new, active=state['active'], messages=len(seen))
      if new and len(state['vehicles']) < MAX_VEHICLES:
        # Settings of another car may not fit this one. It starts with the defaults.
        ident = add(self.params, state, '', seen, platform or '', vin, values={}, new=True)['id']
      if ident is None or (ident == state['active'] and not state['switching']):
        return False
      state['changed'] = time.monotonic()
      switch(self.params, state, ident, self.path)
      self.changed = True
    except Exception:
      cloudlog.exception('vehicle settings: unchanged')
    return self.changed

  def known(self, platform, vin):
    """The recognized car: complete what the saved vehicle did not know about it yet."""
    vehicle = find(self.state, self.state['active']) if self.changed else None
    if vehicle is None or platform in ('', 'MOCK'):
      return
    if vehicle['new'] and vehicle['name'] == 'New vehicle':
      vehicle['name'] = platform
    vehicle['platform'] = vehicle['platform'] or platform
    vehicle['vin'] = vehicle['vin'] or vin_mark(vin)
    try:
      write(self.state, self.path)
    except OSError:
      cloudlog.exception('vehicle settings: name not saved')
