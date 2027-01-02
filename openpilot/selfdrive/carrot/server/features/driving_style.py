"""Driving style, what the car does by itself (passing, turning, lanes for the route) and how long the indicator button holds: one address for the
cockpit and the settings page."""
from aiohttp import web

from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page, unavailable_reason

ALONE = {'auto': 'AutoLaneChange', 'route': 'NavLaneChange'}  # lane changes by itself
# navigation/road_manners.py
MANNERS = {'junction': 'JunctionClear', 'tunnel': 'TunnelRules', 'bikes': 'MotorcycleCare', 'queue': 'ExitQueue', 'signals': 'SignalRules',
           'bus': 'BusFirst'}
LEVELS = (0, 1, 2, 3)  # LongitudinalPersonality: hurry, standard, chill, sloth


def vehicle(params):
  """(whether the styles work with the cruise of this drive, why lane changes by itself do not work or None)."""
  data = params.get('CarParams') or params.get('CarParamsPersistent')
  if not data:
    return False, 'unknown'
  from openpilot.cereal import car
  from openpilot.common.driving_planner import FORMOSA_10, SUNNY_RELEASE, SUNNY_RELEASE_VISION
  with car.CarParams.from_bytes(data) as cp:
    styles = cp.openpilotLongitudinalControl and cp.drivingPlannerMode in (SUNNY_RELEASE, SUNNY_RELEASE_VISION, FORMOSA_10)
    if cp.carFingerprint != 'KIA_EV6' or not cp.enableBsm:
      return styles, 'car'  # who comes from behind is checked with the radars of the EV6 only
  return styles, lamp(params)


def lamp(params):
  """Why the car cannot signal by itself or None."""
  if not (params.get('CarParams') or params.get('CarParamsPersistent')):
    return 'unknown'
  return None if unavailable_reason(params) in (None, 'offroad') else 'lamp'


def manners_reason(params, name, styles, reason):
  """Why one of the five rules of the road does not work or None."""
  if not styles:
    return 'planner'
  return None if name != 'queue' else reason or (None if params.get_bool('NavLaneChange') else 'route')


def state(params):
  styles, reason = vehicle(params)
  return {'ok': True, 'styles': styles, 'style': params.get_int('LongitudinalPersonality') if params.get_bool('DrivingStyles') else None,
          **{name: params.get_bool(key) and reason is None for name, key in ALONE.items()}, 'autoReason': reason,
          'turns': params.get_bool('Ev6NavSignal') and lamp(params) is None, 'turnsReason': lamp(params), 'hold': params.get_bool('SignalUntilChanged'),
          **{name: params.get_bool(key) and manners_reason(params, name, styles, reason) is None for name, key in MANNERS.items()},
          'queueReason': manners_reason(params, 'queue', styles, reason)}


def choose(params, body):
  """Returns why not, or None."""
  if type(body) is not dict or len(body) != 1:
    return 'unknown'
  (name, value), = body.items()
  if name == 'style' and (value is None or type(value) is int and value in LEVELS):
    if value is not None:
      params.put_int('LongitudinalPersonality', value)
    params.put_bool('DrivingStyles', value is not None)
  elif name == 'hold' and type(value) is bool:
    params.put_bool('SignalUntilChanged', value)
  elif name == 'turns' and type(value) is bool:
    if value and (reason := lamp(params)) is not None:
      return reason
    params.put_bool('Ev6NavSignal', value)
  elif name in ALONE and type(value) is bool:
    if value and (reason := vehicle(params)[1]) is not None:
      return reason
    if value:  # never without the rules for lines and for vehicles from behind
      params.put_int('LaneLineCheck', 3)
      params.put_bool('LaneChangeRearGuard', True)
    params.put_bool(ALONE[name], value)
  elif name in MANNERS and type(value) is bool:
    if value and (reason := manners_reason(params, name, *vehicle(params))) is not None:
      return reason
    params.put_bool(MANNERS[name], value)
  else:
    return 'unknown'
  return None


async def api_state(request):
  params = request.app.get('params')
  if params is None:
    return web.json_response({'ok': False, 'error': 'unknown'}, status=503)
  return web.json_response(state(params), headers={'Cache-Control': 'no-store'})


async def api_choose(request):
  require_own_page(request)
  params = request.app.get('params')
  try:
    body = await request.json()
  except ValueError:
    body = None
  reason = 'unknown' if params is None else choose(params, body)
  if reason:
    return web.json_response({'ok': False, 'error': reason}, status=409 if reason in ('car', 'lamp', 'planner', 'route') else 400)
  return web.json_response(state(params))


def register(app):
  app.router.add_get('/api/driving-style', api_state)
  app.router.add_post('/api/driving-style', api_choose)
