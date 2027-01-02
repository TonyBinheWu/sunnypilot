"""Ask a car for its battery, tires and odometer once, while the car is being identified.

Cars do not broadcast most of it where the device can hear it. The requests only read, change nothing, and are only sent while
the panda is still in its diagnostic mode (ELM327), before any control is possible. What is not answered stays unknown.
A car that never answers, for example without the OBD connection, is asked at every ninth start only, so that it starts sooner.
"""
import math
from pathlib import Path
import time

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.car import car_health

PATH = Path('/data/carrot/battery_level.json')
CAR_BUS, OBD_BUS = 0, 1
ANSWER_SECONDS, TOTAL_SECONDS = .25, .8
SWITCH_SECONDS = 1.
BODY_TRIES = 8  # starts at which an EV6 is asked about its doors, also if nothing answers
SILENT, RETRY = 4, 9  # starts without any answer before it is asked less often, and how often then


def kind_of(CP):
  if CP.brand != 'hyundai':
    return 'electric' if str(CP.transmissionType) == 'direct' else 'fuel'
  from opendbc.car.hyundai.values import HyundaiFlags
  return 'electric' if CP.flags & HyundaiFlags.EV else 'hybrid' if CP.flags & HyundaiFlags.HYBRID else 'fuel'


def switch_obd(params, enabled, clock=time.monotonic, sleep=time.sleep):
  """Like card's callback, but bounded: a missing confirmation must never keep the car from starting."""
  params.remove("ObdMultiplexingChanged")
  params.put_bool("ObdMultiplexingEnabled", enabled)
  deadline = clock() + SWITCH_SECONDS
  while not params.get_bool("ObdMultiplexingChanged"):
    if clock() >= deadline:
      return False
    sleep(.01)
  return True


def query(can_recv, can_send, brand, kind, bus=OBD_BUS):
  return car_health.ask(can_send, can_recv, bus, car_health.requests(brand, kind), ANSWER_SECONDS, TOTAL_SECONDS)


def _read(path):
  from openpilot.selfdrive.carrot.bluetooth.model import read_json
  value = read_json(path)
  return value if isinstance(value, dict) else {}


def ask_body(name, before, can_recv, can_send):
  """{tries, said: {address: its first answer or None}} for an EV6, else {}. Apart from the other questions and not as seldom: cars without the
  OBD connection never answer those, and whether the body computer can be reached decides about the keys for locks and tailgate."""
  if name != 'KIA_EV6':
    return {}
  old = before.get('body') if isinstance(before.get('body'), dict) else {}
  tries = old.get('tries') if type(old.get('tries')) is int else 0
  if tries >= BODY_TRIES and tries % RETRY:
    return {'body': {'tries': tries + 1, 'said': None}}
  said = {}
  try:
    car_health.ask(can_send, can_recv, CAR_BUS, car_health.BODY, ANSWER_SECONDS, TOTAL_SECONDS, said=said)
  except Exception:
    cloudlog.exception("body computer query failed")
  told = {f'{ecu.tx:x}': None if data is None else data[:8].hex() for ecu, data in said.items()}
  cloudlog.event("body computer", said=told)
  return {'body': {'tries': 0 if told.get('770') else tries + 1, 'said': told}}


def read_at_start(CP, params, can_recv, can_send, path=PATH, switch=switch_obd):
  # Once FirmwareQueryDone is set the panda may already allow control, for example after card restarted while driving.
  if params.get_bool("FirmwareQueryDone") or not car_health.requests(CP.brand, kind_of(CP)):
    return None
  started, answers, connected, name = time.monotonic(), {}, False, str(CP.carFingerprint)
  before = _read(path)
  silent = before.get('silent', 0) if before.get('car') == name and type(before.get('silent')) is int else 0
  # The way that worked before, else both in turn
  first = OBD_BUS if CP.brand in car_health.brands.AT_OBD else CAR_BUS
  known = before.get('bus') if before.get('car') == name else None
  bus = known if known in (CAR_BUS, OBD_BUS) and silent < SILENT else first if CP.brand == 'hyundai' or silent % 2 == 0 else 1 - first
  found = {}
  if silent < SILENT or silent % RETRY == 0:
    try:
      try:
        connected = bus == CAR_BUS or switch(params, True)
        if connected:
          answers = query(can_recv, can_send, CP.brand, kind_of(CP), bus)
      finally:
        # pandad applies this before it applies the car's safety model, even if the confirmation comes late.
        if bus == OBD_BUS:
          switch(params, False)
      found = car_health.readings(answers, CP.brand, kind_of(CP), name)
    except Exception:
      cloudlog.exception("battery level query failed")
    # No distances in the log
    cloudlog.event("battery level", level=found.get('level'), connected=connected, bus=bus,
                   answers=[f'{ecu.tx:x}:{request}:{len(data)}' for (ecu, request), data in answers.items()],
                   seconds=round(time.monotonic() - started, 3))
  found |= ask_body(name, before if before.get('car') == name else {}, can_recv, can_send)
  try:
    from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
    atomic_json(path, {'car': name, 'level': found.pop('level', None), 'silent': 0 if answers else silent + 1,
                       'bus': bus if answers else known, **found}, 0o644)
  except OSError:
    cloudlog.exception("battery level not saved")
  return saved(name, path)[1]


def saved(car, path=PATH):
  """(asked, level) of the last start of this car."""
  value = _read(path)
  if value.get('car') != car:
    return False, None
  level = value.get('level')
  return True, float(level) if type(level) in (int, float) and math.isfinite(level) and 0 < level <= 1 else None


def body_answers(car, path=PATH):
  """{address: first answer or None} of the last start, on the bus where it can be asked while the car is on. None: it was not asked."""
  value = _read(path)
  body = value.get('body') if value.get('car') == car else None
  said = body.get('said') if isinstance(body, dict) else None
  return {k: v if isinstance(v, str) else None for k, v in said.items()} if isinstance(said, dict) and said else None


def details(car, path=PATH):
  """What else this car told at the last start: {health, energy, odometer, fuel, fuel_share, twelve: {charge, volts, amps, celsius},
  tires: {fl..rr} or {low, high} where the wheels are not known}"""
  value = _read(path)
  if value.get('car') != car:
    return {}

  def numbers(row, names):
    return {k: row[k] for k in names if type(row.get(k)) in (int, float) and math.isfinite(row[k])} if isinstance(row, dict) else {}
  result = numbers(value, ('health', 'energy', 'odometer', 'fuel', 'fuel_share'))
  for key, names in (('twelve', ('charge', 'volts', 'amps', 'celsius')), ('tires', ('fl', 'fr', 'rl', 'rr', 'low', 'high'))):
    if row := numbers(value.get(key), names):
      result[key] = row
  return result
