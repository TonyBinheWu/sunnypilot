"""Ask a Hyundai, Kia or Genesis for its battery, tires and odometer once, while the car is being identified.

These cars do not broadcast most of it where the device can hear it. The requests only read, change nothing, and are only sent while
the panda is still in its diagnostic mode (ELM327), before any control is possible. What is not answered stays unknown.
A car that never answers, for example without the OBD connection, is asked at every eighth start only, so that it starts sooner.
"""
import math
from pathlib import Path
import time

from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.car import car_health

PATH = Path('/data/carrot/battery_level.json')
OBD_BUS = 1
ANSWER_SECONDS, TOTAL_SECONDS = .25, .6
SWITCH_SECONDS = 1.
SILENT, RETRY = 3, 8  # starts without any answer before it is asked less often, and how often then


def kind_of(CP):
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


def query(can_recv, can_send, kind):
  answers = car_health.ask(can_send, can_recv, OBD_BUS, car_health.requests(kind), ANSWER_SECONDS, TOTAL_SECONDS)
  if kind == 'electric' and answers and car_health.CONVERTER not in answers:  # since 2025 under another number
    answers |= car_health.ask(can_send, can_recv, OBD_BUS, (car_health.CONVERTER_NEW,), ANSWER_SECONDS, TOTAL_SECONDS)
  return answers


def _read(path):
  from openpilot.selfdrive.carrot.bluetooth.model import read_json
  value = read_json(path)
  return value if isinstance(value, dict) else {}


def read_at_start(CP, params, can_recv, can_send, path=PATH, switch=switch_obd):
  # Once FirmwareQueryDone is set the panda may already allow control, for example after card restarted while driving.
  if CP.brand != 'hyundai' or params.get_bool("FirmwareQueryDone"):
    return None
  started, answers, connected, name = time.monotonic(), {}, False, str(CP.carFingerprint)
  before = _read(path)
  silent = before.get('silent', 0) if before.get('car') == name and type(before.get('silent')) is int else 0
  found = {}
  if silent < SILENT or silent % RETRY == 0:
    try:
      try:
        connected = switch(params, True)
        if connected:
          answers = query(can_recv, can_send, kind_of(CP))
      finally:
        # pandad applies this before it applies the car's safety model, even if the confirmation comes late.
        switch(params, False)
      found = car_health.readings(answers, kind_of(CP), name)
    except Exception:
      cloudlog.exception("battery level query failed")
    # No distances in the log
    cloudlog.event("battery level", level=found.get('level'), connected=connected, answers=[f'{a:x}:{i:04x}:{len(d)}' for (a, i), d in answers.items()],
                   seconds=round(time.monotonic() - started, 3))
  try:
    from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
    atomic_json(path, {'car': name, 'level': found.pop('level', None), 'silent': 0 if answers else silent + 1, **found}, 0o644)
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


def details(car, path=PATH):
  """What else this car told at the last start: {health, energy, odometer, fuel, twelve: {charge, volts, amps, celsius}, tires: {fl..rr}}"""
  value = _read(path)
  if value.get('car') != car:
    return {}

  def numbers(row, names):
    return {k: row[k] for k in names if type(row.get(k)) in (int, float) and math.isfinite(row[k])} if isinstance(row, dict) else {}
  result = numbers(value, ('health', 'energy', 'odometer', 'fuel'))
  for key, names in (('twelve', ('charge', 'volts', 'amps', 'celsius')), ('tires', ('fl', 'fr', 'rl', 'rr'))):
    if row := numbers(value.get(key), names):
      result[key] = row
  return result
