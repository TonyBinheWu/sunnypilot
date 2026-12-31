"""Reviewable settings shared by local onboarding and scoped FormosaLink support."""
import hashlib
import json

from openpilot.common.recommended_settings import DISPLAY_DEFAULTS
from .reconfigure import LOCK, SetupError

# Small bounded sets, independent of arbitrary backup keys and device identity.
OPTIONS = {
  'ShowLaneInfo': range(-1, 3), 'ShowRadarInfo': range(4), 'ShowDateTime': range(4),
  'ShowDeviceState': (0, 1), 'ShowTpms': range(4), 'ShowCustomBrightness': range(5, 101, 5),
  'ClusterHudRadarSourceColor': (0, 1), 'DrivingSceneView': (-1, 0, 1, 2, 3), 'DeviceSceneDim': (False, True),
  'CruiseSpeedUnitBasic': range(1, 11), 'SunnyCruisePlanner': (0, 1, 2, 3), 'DynamicExperimentalControl': (False, True),
  'Ev6AngleServo': (0, 1, 2), 'SteerSpeedBands': (False, True), 'KiaTurnInAssist': (False, True),
  'LaneLineCheck': (0, 1, 2, 3),
}
OBSERVE = ('OpenpilotEnabledToggle', 'ExperimentalMode', 'SunnyAutoLongitudinal', 'NNFF', 'NNFFLite',
           'SunnySpeedLimit', 'SunnyVisionCurve', 'SunnyMapCurve', 'LaneChangeBsd', 'AutoEngage',
           'CarrotVisionEnabled', 'EnableCornerRadar', 'EnableRadarTracks')


def supported_longitudinal(raw):
  if not raw:
    return False
  try:
    from openpilot.cereal import car
    with car.CarParams.from_bytes(raw) as cp:
      return bool(cp.carFingerprint and cp.brand not in ('', 'mock') and cp.openpilotLongitudinalControl
                  and not cp.passive and not cp.dashcamOnly)
  except Exception:
    return False


def steering(raw, params):
  """What makes torque steered cars follow bends and turns. The angle servo only where its tables were measured."""
  if not raw:
    return {}
  try:
    from openpilot.cereal import car
    from openpilot.selfdrive.controls.lib import hkg_servo
    from ..steering_settings import choices
    with car.CarParams.from_bytes(raw) as cp:
      offered = choices(cp)
      targets = {key: True for key in ('SteerSpeedBands', 'KiaTurnInAssist') if key in offered}
      if 'Ev6AngleServo' in offered and hkg_servo.measured(cp):
        targets['Ev6AngleServo'] = max(1, params.get_int('Ev6AngleServo'))  # who has it up to 125 km/h keeps that
    return targets
  except Exception:
    return {}


def tells_lines(raw):
  """Cars whose own camera says how the lines are painted."""
  try:
    from openpilot.cereal import car
    with car.CarParams.from_bytes(raw) as cp:
      return cp.brand == 'hyundai'
  except Exception:
    return False


def preview(params):
  raw = params.get('CarParamsPersistent')
  available = {k.decode() if isinstance(k, bytes) else k for k in params.all_keys()}
  targets = DISPLAY_DEFAULTS.copy()
  if supported_longitudinal(raw) and params.get_bool('OpenpilotEnabledToggle'):
    targets['CruiseSpeedUnitBasic'] = 10
    if {'SunnyCruisePlanner', 'DynamicExperimentalControl'} <= available:
      targets.update(SunnyCruisePlanner=2, DynamicExperimentalControl=True)
  targets |= steering(raw, params)
  if supported_longitudinal(raw) and tells_lines(raw) and str(params.get('LanguageSetting') or '') in ('zh-CHT', 'main_zh-CHT'):
    targets['LaneLineCheck'] = 3  # the rules of Taiwan
  values = {}
  for key in (*OPTIONS, *OBSERVE):
    if key in available:
      value = params.get(key)
      if value is None or type(value) in (int, bool):
        values[key] = value
  targets = {k: v for k, v in targets.items() if k in values}
  # Also invalidate a preview when the last fingerprint changes. Never export CarParams.
  digest = hashlib.sha256(raw or b'')
  digest.update(json.dumps([values, targets], sort_keys=True).encode())
  return {'revision': digest.hexdigest(), 'values': values, 'targets': targets,
          'options': {k: list(OPTIONS[k]) for k in targets}}


def apply(params, body, guard, record):
  with LOCK:
    guard()
    previous_car = params.get('CarParamsPersistent')
    state = preview(params)
    if not isinstance(body, dict) or set(body) != {'revision', 'changes'}:
      raise SetupError('invalid_selection')
    if state['revision'] != body['revision']:
      raise SetupError('settings_changed')
    changes = body['changes']
    if not isinstance(changes, dict) or not changes:
      raise SetupError('invalid_selection')
    for key, value in changes.items():
      if (key not in state['targets'] or type(value) is not type(state['targets'][key])
          or value not in state['options'][key]):
        raise SetupError('invalid_selection')
    before = state['values']
    written = {}
    try:
      for key, value in changes.items():
        if before[key] == value:
          continue
        guard()
        if params.get(key) != before[key] or params.get('CarParamsPersistent') != previous_car:
          raise SetupError('settings_changed')
        written[key] = value
        params.put(key, value)
        if params.get(key) != value:
          raise SetupError('write_failed')
      guard()
      after = preview(params)
      if (after['values'] != {**before, **changes} or after['targets'] != state['targets']
          or params.get('CarParamsPersistent') != previous_car):
        raise SetupError('settings_changed')
    except Exception as exc:
      failed = []
      for key, intended in reversed(written.items()):
        try:
          current = params.get(key)
          if current == intended:
            if before[key] is None:
              params.remove(key)
            else:
              params.put(key, before[key])
          if params.get(key) != before[key]:
            failed.append(key)
        except Exception:
          failed.append(key)
      raise SetupError('rollback_incomplete' if failed else getattr(exc, 'code', 'write_failed'), rollback_failed=failed) from exc
    for key, value in written.items():
      record(key, before[key], value)
    return {**after, 'applied': written}
