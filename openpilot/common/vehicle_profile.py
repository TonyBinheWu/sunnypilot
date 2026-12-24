"""Hyundai/Kia/Genesis and Toyota/Lexus get every feature. Other brands only get basic lane centering and following.

The values are applied whenever another brand is recognized, before its interface reads
them. The previous settings are kept and return with the next vehicle that gets every feature.
"""
import json
import os
import tempfile

from openpilot.common.params import UnknownKeyName
from openpilot.common.swaglog import cloudlog

FULL_BRANDS = ("hyundai", "toyota")
BACKUP_PATH = os.path.join(os.environ.get("CARROT_DATA_DIR", "/data/carrot"), "state", "basic_profile_backup.json")

BASIC = {
  # engagement and speed
  "AlwaysLateral": 0, "AutoEngage": 0, "AutoCruiseControl": 0, "AutoGasTokSpeed": 0, "SoftHoldOnCancel": False,
  "SpeedFromPCM": 1, "SunnyAutoLongitudinal": False, "DynamicExperimentalControl": False, "SunnyCruisePlanner": 0,
  "SunnyVisionCurve": False, "SunnyMapCurve": False, "SunnySpeedLimit": False, "FormosaCameraLimit": False,
  # turns and lane changes
  "SunnyLaneTurn": False, "SunnyLaneCenter": False, "AutoTurnControl": 0, "AutoTurnMapChange": 0, "AutoBlinkerControl": 0,
  "BlinkerLatchedTurn": 0, "ManualLaneChangeIndicator": False, "ManualTurnIndicator": False,
  "ModelDesireIndicator": False, "ModelPathIndicator": False, "OnnxBsdEnabled": 0,
  # steering tuning made for another vehicle
  "NNFF": 0, "NNFFLite": 0, "LateralTorqueCustom": 0, "CustomSteerMax": 0, "CustomSteerDeltaUp": 0,
  "CustomSteerDeltaDown": 0, "CustomSteerDeltaUpLC": 0, "CustomSteerDeltaDownLC": 0, "SteerActuatorDelay": 0,
  "CustomSR": 0, "DisableMinSteerSpeed": 0, "LowSpeedRadarGuard": False,
  # vehicle additions
  "EnableRadarTracks": 0, "EnableCornerRadar": 0, "CommaPedalEnabled": 0, "MuteDoor": 0, "MuteSeatbelt": 0,
  "TeslaAutoTurnSignals": False, "TeslaAutoSpeedLimit": False, "TeslaCanTrafficStop": False,
  "TeslaManualLaneSignals": False, "TeslaModelDesireSignals": False, "TeslaModelPathSignals": False,
}
# The manager resets these on every start, so there is nothing to give back.
BASIC_SESSION = {
  "TrafficLightDetectMode": 0, "SignalAssistMode": 0, "TurnSpeedControlMode": 0, "AutoNaviSpeedCtrlMode": 0,
  "VehicleNaviCanControl": 0, "VehicleSpeedCameraControlMode": 0, "AutoRoadSpeedLimitOffset": -1,
}


def _read(path):
  try:
    with open(path, encoding="utf-8") as f:
      value = json.load(f)
    return value if isinstance(value, dict) else {}
  except (OSError, ValueError):
    return {}


def _write(path, value):
  os.makedirs(os.path.dirname(path), exist_ok=True)
  fd, name = tempfile.mkstemp(prefix=".basic-", dir=os.path.dirname(path))
  try:
    with os.fdopen(fd, "w", encoding="utf-8") as f:
      json.dump(value, f)
      f.flush()
      os.fsync(f.fileno())
    os.replace(name, path)
  finally:
    if os.path.exists(name):
      os.unlink(name)


def _get(params, key):
  try:
    return params.get(key)
  except UnknownKeyName:  # a staged update can briefly run with the previous registry
    return None


def _apply_basic(params, path):
  current = {key: _get(params, key) for key in (*BASIC, *BASIC_SESSION)}
  changes = {key: value for key, value in (BASIC | BASIC_SESSION).items() if current[key] is not None and current[key] != value}
  # The first backup holds the settings of the fully supported vehicle. Later drives only add to it.
  saved = _read(path)
  backup = {key: current[key] for key in changes if key in BASIC} | saved
  if backup != saved:
    try:
      _write(path, backup)
    except OSError:
      cloudlog.exception("basic profile: settings could not be backed up")
  for key, value in changes.items():
    params.put(key, value)


def _restore(params, path):
  saved = _read(path)
  for key, value in saved.items():
    # Keep anything the driver changed in the meantime.
    if key in BASIC and _get(params, key) == BASIC[key]:
      params.put(key, value)
  if saved:
    os.unlink(path)


def apply_vehicle_profile(params, brand, path=None):
  """Returns whether the vehicle gets every feature. Unrecognized cars change nothing."""
  path = path or BACKUP_PATH
  full = brand in FULL_BRANDS
  if full:
    _restore(params, path)
  elif brand != "mock":
    _apply_basic(params, path)
  return full
