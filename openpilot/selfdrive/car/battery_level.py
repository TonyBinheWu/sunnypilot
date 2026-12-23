"""Ask the EV6 battery computer for its charge once, while the car is being identified.

The EV6 broadcasts no charge the device can hear. The request reads one value, changes nothing, and is only sent while
the panda is still in its diagnostic mode (ELM327), before any control is possible. No answer leaves the value unknown.
"""
import math
from pathlib import Path
import time

from opendbc.car.hyundai.values import CAR
from opendbc.car.isotp_parallel_query import IsoTpParallelQuery
from openpilot.common.swaglog import cloudlog

CARS = (CAR.KIA_EV6, CAR.KIA_EV6_PE)
PATH = Path('/data/carrot/battery_level.json')
BATTERY = 0x7e4
OBD_BUS = 1
REQUEST, RESPONSE = b'\x22\x01\x05', b'\x62\x01\x05'
# Bytes after RESPONSE. Checked against recorded answers of 2021-2025 cars in OBDb/Kia-EV6.
LENGTH, CHARGE = 43, 31
ANSWER_SECONDS, TOTAL_SECONDS = .25, .5
SWITCH_SECONDS = 1.


def decode(data):
  """Displayed charge, 0-1, or None if this is not the known answer."""
  if data is None or len(data) != LENGTH or not 0 < data[CHARGE] <= 200:
    return None
  return data[CHARGE] / 200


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


def query(can_recv, can_send):
  answers = IsoTpParallelQuery(can_send, can_recv, OBD_BUS, [BATTERY], [REQUEST], [RESPONSE],
                               response_pending_timeout=ANSWER_SECONDS).get_data(ANSWER_SECONDS, TOTAL_SECONDS)
  return answers.get((BATTERY, None))


def read_at_start(CP, params, can_recv, can_send, path=PATH, switch=switch_obd):
  # Once FirmwareQueryDone is set the panda may already allow control, for example after card restarted while driving.
  if CP.carFingerprint not in CARS or params.get_bool("FirmwareQueryDone"):
    return None
  started, data, connected = time.monotonic(), None, False
  try:
    try:
      connected = switch(params, True)
      if connected:
        data = query(can_recv, can_send)
    finally:
      # pandad applies this before it applies the car's safety model, even if the confirmation comes late.
      switch(params, False)
  except Exception:
    cloudlog.exception("battery level query failed")
  level = decode(data)
  cloudlog.event("battery level", level=level, connected=connected, answer=data.hex() if data else None,
                 seconds=round(time.monotonic() - started, 3))
  try:
    from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
    atomic_json(path, {'car': str(CP.carFingerprint), 'level': level}, 0o644)
  except OSError:
    cloudlog.exception("battery level not saved")
  return level


def saved(car, path=PATH):
  """(asked, level) of the last start of this car."""
  from openpilot.selfdrive.carrot.bluetooth.model import read_json
  value = read_json(path)
  if not isinstance(value, dict) or value.get('car') != car:
    return False, None
  level = value.get('level')
  return True, float(level) if type(level) in (int, float) and math.isfinite(level) and 0 < level <= 1 else None
