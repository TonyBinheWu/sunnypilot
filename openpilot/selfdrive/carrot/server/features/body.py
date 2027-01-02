"""Doors, locks, tailgate and mirrors of the EV6 for the cockpit, and the requests to lock, unlock and move the tailgate.

Only asks. The car's process decides and the Panda checks again, see selfdrive/car/body_control.py. Unlocking and the tailgate need the PIN of the
phone that moves the car, with the same limits: only a phone in the same network, never with the public password of the hotspot. The PIN is good for
ten minutes on the page that entered it. Nothing of this can be reached over the internet.
"""
import asyncio
import json
import secrets
import time

from aiohttp import web

from openpilot.selfdrive.car import battery_level, body_control, body_state
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
from openpilot.selfdrive.carrot.server.features import remote_move
from openpilot.selfdrive.carrot.server.parked_indicator import require_own_page

FRESH = 3.
KNOWN = 600.  # s that a page keeps the right after the PIN
GUARDED = ('unlock', 'tailgate')


def clock():
  return time.clock_gettime(time.CLOCK_BOOTTIME)


def state(now, file=None):
  """What the car told, with its age. None for a car that is not known."""
  value = read_json(file or body_state.FILE)
  if not isinstance(value, dict) or type(value.get('stamp')) not in (int, float) or now < value['stamp']:
    return None
  age = now - value['stamp']
  return {**{k: value.get(k) for k in ('locked', 'tailgate', 'mirrors', 'doors')}, 'fresh': age < FRESH, 'age': round(age)}


def unavailable(params):
  """Why there are no buttons. 'car': there is nothing to say about it, 'not_asked', 'no_answer': the body computer was not asked at the start, or
  said nothing."""
  data = params.get('CarParams') or params.get('CarParamsPersistent') if params is not None else None
  if not data:
    return 'car'
  from openpilot.cereal import car
  with car.CarParams.from_bytes(data) as cp:
    if cp.carFingerprint != 'KIA_EV6':
      return 'car'
    ready = body_control.available(cp)
    name = str(cp.carFingerprint)
  said = battery_level.body_answers(name)
  if said is None:
    return 'not_asked'
  if not said.get('770'):
    return 'no_answer'
  if not params.get_bool(body_control.PARAM):
    return 'off'
  if params.get_bool('IsOffroad') or params.get_bool('ForceOffroadObserver'):
    return 'offroad'
  return None if ready else 'restart'


def answered():
  """Which computers of the car could be reached at the start, for whoever looks into it: [[address, answer or None]]."""
  return [[address, said] for address, said in (battery_level.body_answers('KIA_EV6') or {}).items()]


def last(now):
  value = read_json(body_control.ROOT / 'state.json', {})
  if not isinstance(value, dict) or type(value.get('stamp')) is not float or not 0 <= now - value['stamp'] < 60:
    return None
  return {**{k: value.get(k) for k in ('action', 'reason', 'said', 'request')}, 'running': value.get('running') is True and now - value['stamp'] < 1}


class Keys:
  """Pages that gave the PIN: {key: (address, until)}"""
  def __init__(self, pins, now=time.monotonic):
    self.pins, self.now, self.known, self.lock = pins, now, {}, asyncio.Lock()
    self.version = None

  def good(self, key, address):
    version = self.pins.version()
    if version is None or version != self.version:
      self.known.clear()  # another PIN
    row = self.known.get(key) if isinstance(key, str) else None
    return row is not None and row[0] == address and self.now() < row[1]

  async def enter(self, pin, address):
    """A new key, or why not."""
    async with self.lock:
      left = await asyncio.to_thread(self.pins.left)
      if left is None:
        return None, 'pin_none'
      if left == 0:
        return None, 'pin_blocked'
      if not isinstance(pin, str) or not await asyncio.to_thread(self.pins.check, pin):
        return None, 'pin_blocked' if left == 1 else 'pin_wrong'
      version = self.pins.version()
      if version != self.version:
        self.known, self.version = {}, version
      self.known = {k: row for k, row in self.known.items() if self.now() < row[1]}
      key = secrets.token_urlsafe(24)
      self.known[key] = address, self.now() + KNOWN
      return key, None


def answer(error, status=409):
  return web.json_response({'ok': False, 'error': error}, status=status)


async def api_state(request):
  value = await asyncio.to_thread(state, clock())
  why = await asyncio.to_thread(unavailable, request.app.get('params'))
  return web.json_response({'ok': True, 'state': value, 'unavailable': why, 'last': last(time.monotonic()),
                            'answered': [] if why == 'car' else await asyncio.to_thread(answered)}, headers={'Cache-Control': 'no-store'})


async def api_switch(request):
  require_own_page(request)
  try:
    on = (await request.json())['on']
  except (ValueError, KeyError, TypeError):
    return answer('unknown', 400)
  params = request.app.get('params')
  if type(on) is not bool or unavailable(params) in ('car', *(('no_answer', 'not_asked') if on else ())):
    return answer('unknown', 400)
  await asyncio.to_thread(params.put_bool, body_control.PARAM, on)
  return web.json_response({'ok': True})


async def api_ask(request):
  require_own_page(request)
  try:
    body = await request.json()
    action = body['action']
    if action not in body_control.ACTIONS:
      raise ValueError
  except (ValueError, KeyError, TypeError, json.JSONDecodeError):
    return answer('unknown', 400)
  if refused := await remote_move.refusal(request):
    return answer(refused, 403)
  if reason := await asyncio.to_thread(unavailable, request.app.get('params')):
    return answer(reason)
  keys, key = request.app['body_keys'], body.get('key')
  if action in GUARDED and not keys.good(key, request.remote):
    if 'pin' not in body:
      return answer('pin', 403)
    key, why = await keys.enter(body['pin'], request.remote)
    if why:
      return answer(why, 403)
  stamp = time.monotonic()
  atomic_json(body_control.ROOT / 'request.json', {'stamp': stamp, 'action': action})
  for _ in range(round(body_control.ACCEPT / .05) + 2):
    await asyncio.sleep(.05)
    found = last(time.monotonic())
    if found is not None and found['request'] == stamp:
      return web.json_response({'ok': True, 'last': found, **({'key': key} if action in GUARDED else {})})
  return web.json_response({'ok': False, 'error': 'no_answer_device', **({'key': key} if action in GUARDED else {})}, status=503)


def register(app):
  app['body_keys'] = Keys(remote_move.PinStore(remote_move.DIRECTORY))
  app.router.add_get('/api/body', api_state)
  app.router.add_post('/api/body', api_ask)
  app.router.add_post('/api/body/switch', api_switch)
