"""Steering settings of Hyundai, Kia and Genesis cars for the advanced section of the web home. Changed only while parked."""
import asyncio
import json

from aiohttp import web

from .intro.reconfigure import LOCK, SetupError
from .vehicle import apply_change, change

BOOLS = frozenset({'KiaTaco2Torque', 'SteerSpeedBands', 'LowSpeedSteerReserve', 'HkgPhase1Assist', 'KiaTurnInAssist', 'Ev6ServoLearningReset'})
TORQUE_LIMITS = (0, 270, 330, 384, 409)
NUMBERS = {'CustomSteerDeltaUp': range(51), 'CustomSteerDeltaDown': range(51), 'SteerActuatorDelay': range(301),
           'LatSmoothSec': range(1, 31), 'CustomSR': range(301)}


def choices(CP):
  """The settings that do something in this car, with the values they accept. Empty for other brands."""
  if CP.brand != 'hyundai' or CP.dashcamOnly or CP.notCar:
    return {}
  from opendbc.car.hyundai import kia_taco2
  from opendbc.car.hyundai.low_speed_steer_reserve import supports_reserve
  from opendbc.car.hyundai.phase1 import KIA_TURN_PLATFORMS, supports_phase1
  from openpilot.selfdrive.controls.lib import hkg_servo
  torque = str(CP.steerControlType) == 'torque'
  result = {}
  if hkg_servo.supported(CP):
    result |= {'Ev6AngleServo': (0, 1, 2) if hkg_servo.measured(CP) else (0, 1), 'Ev6ServoLearning': (0, 1, 2), 'Ev6ServoLearningReset': (1,)}
  if kia_taco2.supported(CP):
    result[kia_taco2.switch(CP)] = (0, 1)
  if supports_reserve(CP):
    result['LowSpeedSteerReserve'] = (0, 1)
  if supports_phase1(CP):
    result['HkgPhase1Assist'] = (0, 1)
  if CP.carFingerprint in KIA_TURN_PLATFORMS and CP.minSteerSpeed < 30 / 3.6:
    result['KiaTurnInAssist'] = (0, 1)
  if torque:
    result['CustomSteerMax'] = TORQUE_LIMITS
  return result | {key: value for key, value in NUMBERS.items() if torque or not key.startswith('CustomSteerDelta')}


def describe(params):
  """(accepted values per setting, what limits the servo to low speeds or None)"""
  raw = params.get('CarParamsPersistent')
  if not raw:
    return {}, None
  from openpilot.cereal import car
  from opendbc.car.hyundai import kia_taco2
  from opendbc.car.hyundai.low_speed_steer_reserve import supports_reserve
  from opendbc.car.hyundai.values import uses_ev6_adas_torque
  with car.CarParams.from_bytes(raw) as CP:
    accepted = choices(CP)
    follows_demand = supports_reserve(CP) and not uses_ev6_adas_torque(CP) and not kia_taco2.enabled(CP, params)
  blocked = None
  if params.get_int('LateralTorqueCustom') > 0:
    blocked = 'custom'
  elif follows_demand and (params.get_bool('LowSpeedSteerReserve') or ('HkgPhase1Assist' in accepted and params.get_bool('HkgPhase1Assist'))):
    blocked = 'demand'
  return accepted, blocked


def summary(params):
  accepted, blocked = describe(params)
  if not accepted:
    return {'supported': False}
  text = params.get('Ev6ServoLearningStatus') if 'Ev6ServoLearning' in accepted else None
  return {
    'supported': True, 'blocked': blocked,
    'choices': {key: list(value) for key, value in accepted.items() if key not in NUMBERS and key != 'Ev6ServoLearningReset'},
    'ranges': {key: [value[0], value[-1]] for key, value in accepted.items() if key in NUMBERS},
    'values': {key: int(params.get_bool(key)) if key in BOOLS else params.get_int(key) for key in accepted},
    'bands': band_summary(params) if 'SteerSpeedBands' in accepted else None,
    'learning': text[:300] if isinstance(text, str) else '',
  }


def band_summary(params):
  from opendbc.car.hyundai import kia_taco2
  return {'speeds': [round(v * 3.6) for v in kia_taco2.SPEEDS], 'values': kia_taco2.saved_tune(params)._asdict(),
          'defaults': kia_taco2.DEFAULT_TUNE._asdict(), 'ranges': kia_taco2.TUNE_RANGE._asdict()}


def change_bands(params, body, guard, record):
  """All values of the speed bands at once, or null for the defaults."""
  from opendbc.car.hyundai import kia_taco2
  accepted, _ = describe(params)
  if 'SteerSpeedBands' not in accepted or not isinstance(body, dict) or set(body) != {'values'}:
    raise SetupError('invalid_selection')
  values, text = body['values'], ''
  if values is not None:
    text = json.dumps(values)
    tune = kia_taco2.parse(text)
    if not isinstance(values, dict) or set(values) != set(tune._fields) or any(list(row) != values[name] for name, row in tune._asdict().items()):
      raise SetupError('invalid_selection')
  with LOCK:
    guard()
    before = params.get('SteerSpeedBandValues') or ''
    if before == text:
      return False
    params.put('SteerSpeedBandValues', text)
    if (params.get('SteerSpeedBandValues') or '') != text:
      raise SetupError('write_failed')
    record('SteerSpeedBandValues', before, text)
  return True


async def api_bands(request):
  return await apply_change(request, change_bands)


async def api_summary(_request):
  from ..services import params
  if not params.HAS_PARAMS or params.Params is None:
    return web.json_response({'ok': False, 'error': 'params_unavailable'}, status=503)
  try:
    value = await asyncio.to_thread(lambda: summary(params.Params()))
  except Exception:
    return web.json_response({'ok': False, 'error': 'vehicle_unavailable'}, status=503)
  return web.json_response({'ok': True, **value}, headers={'Cache-Control': 'no-store'})


def change_steering(params, body, guard, record):
  accepted, _ = describe(params)
  if not accepted:
    raise SetupError('invalid_selection')
  return change(params, body, guard, record, accepted, BOOLS)


async def api_change(request):
  return await apply_change(request, change_steering)


def register(app: web.Application) -> None:
  app.router.add_get('/api/vehicle/steering', api_summary)
  app.router.add_post('/api/vehicle/steering', api_change)
  app.router.add_post('/api/vehicle/steering/bands', api_bands)
