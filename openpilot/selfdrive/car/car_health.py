"""What a car answers to a few read requests, taken apart and checked. See battery_level.py for when they are sent.

Hyundai, Kia and Genesis are here, the other brands in car_health_brands.py. Their computers answer in the same way in all models. Where there are several layouts, the length of the answer tells which one it is.
The requests and layouts are from OBDb (https://github.com/OBDb, CC BY-SA 4.0, changed: only a few values, chosen by length) and were compared
with the answers recorded there. A value that cannot be true is left out, never guessed.
"""
import time

from opendbc.car.can_definitions import CanData
from opendbc.car.uds import CanClient, IsoTpMessage
from openpilot.selfdrive.car import car_health_brands as brands

BATTERY, CONVERTER, CONVERTER_NEW = (brands.BATTERY, '220105'), (brands.ecu(0x7e5), '22e011'), (brands.ecu(0x7e5), '22e101')
TIRES, CLUSTER = (brands.ecu(0x7a0), '22c00b'), (brands.ecu(0x7c6), '22b002')
# The EV6: how the doors are, and which of the other computers can be reached this way at all. Questions only: read a value, or 'are you there' (3e00).
# 0x770 body, 0x7a0 tires and lamps, 0x7a5 key, 0x7b1 parking, which is known to answer on this bus. See body_control.py
BODY = tuple((brands.ecu(address), request) for address, requests in
             ((0x770, ('22bc03', '22bc04', '3e00')), (0x7a0, ('22c00b', '3e00')), (0x7a5, ('3e00',)), (0x7b1, ('3e00',))) for request in requests)
PENDING = 0x78
# Rear wheels in the older layout: which side comes first is not the same everywhere. Not listed: only the front is told.
RIGHT_FIRST = ('GENESIS_G70', 'HYUNDAI_IONIQ_EV', 'HYUNDAI_IONIQ_HEV', 'HYUNDAI_IONIQ_PHEV', 'HYUNDAI_PALISADE', 'HYUNDAI_SANTA_FE', 'HYUNDAI_VELOSTER',
               'KIA_K7', 'KIA_FORTE', 'KIA_NIRO_PHEV', 'KIA_NIRO_HEV_2021', 'KIA_STINGER')
LEFT_FIRST = ('HYUNDAI_ELANTRA', 'HYUNDAI_KONA', 'HYUNDAI_SANTA_FE_HEV', 'KIA_CEED', 'KIA_NIRO_EV', 'KIA_OPTIMA')


def requests(brand, kind):
  """[(ECU, request)] for a car. kind: 'electric', 'hybrid' or anything else."""
  if brand == 'hyundai':
    return [*((BATTERY, CONVERTER, CONVERTER_NEW) if kind == 'electric' else (BATTERY,) if kind == 'hybrid' else ()), TIRES, CLUSTER]
  return [(ecu, request) for ecu, request, _ in brands.requests(brand, kind == 'electric')]


class _Talk:
  """The requests to one computer, one after the other. One that does not answer at all is not asked again."""
  def __init__(self, ecu, asked, send, bus, wait):
    self.ecu, self.asked, self.wait, self.waiting = ecu, list(asked), wait, []
    client = CanClient(send, self._take, ecu.tx, ecu.rx, bus, sub_addr=ecu.sub)
    self.message = IsoTpMessage(client, timeout=0, separation_time=0.01)
    self.found, self.said, self.answered, self.until = {}, None, False, 0.  # said: the first answer, also a refusal

  def _take(self):
    taken, self.waiting = self.waiting, []
    return taken

  def next(self, now):
    if self.asked:
      self.waiting = []
      self.message.send(bytes.fromhex(self.asked[0]))
      self.until = now + self.wait

  def step(self, now):
    """Whether there is still something to wait for."""
    if not self.asked:
      return False
    try:
      data, moving = self.message.recv()
    except Exception:
      data, moving = b'', False  # damaged, go on with the next request
    if moving:
      self.answered, self.until = True, now + self.wait
    if data is not None:
      self.answered, self.said = True, self.said or bytes(data)
      request = bytes.fromhex(self.asked[0])
      if len(data) > 2 and data[0] == 0x7f and data[2] == PENDING:
        self.until = now + self.wait
        return True
      if data[:len(request)] == bytes([request[0] + 0x40]) + request[1:]:
        self.found[self.ecu, self.asked[0]] = data[len(request):]
    elif now <= self.until:
      return True
    elif not self.answered:
      self.asked = []
      return False
    self.asked.pop(0)
    self.next(now)
    return bool(self.asked)


def ask(can_send, can_recv, bus, asked, answer_seconds, total_seconds, clock=time.monotonic, said=None):
  """{(ECU, request): the answer after the repeated request}. All computers at the same time."""
  def send(address, data, on):
    can_send([CanData(address, data, on)])
  can_recv()  # what has waited
  by_ecu = {}
  for ecu, request in asked:
    by_ecu.setdefault(ecu, []).append(request)
  talks = [_Talk(ecu, rows, send, bus, answer_seconds) for ecu, rows in by_ecu.items()]
  start = clock()
  for talk in talks:
    talk.next(start)
  busy = talks
  while busy and clock() - start < total_seconds:
    for packet in can_recv(wait_for_one=True):
      for message in packet:
        if message.src == bus:
          for talk in busy:
            # One address may answer for several computers, the first byte tells which
            if message.address == talk.ecu.rx and (talk.ecu.sub is None or message.dat[:1] == bytes([talk.ecu.sub])):
              talk.waiting.append((message.address, message.dat, message.src))
    now = clock()
    busy = [talk for talk in busy if talk.step(now)]
  if said is not None:
    said.update({talk.ecu: talk.said for talk in talks})
  return {key: data for talk in talks for key, data in talk.found.items()}


def _number(data, start, size=2):
  return int.from_bytes(data[start:start + size], 'big')


def battery(data, electric=True):
  """The driving battery: {level 0-1, health in %, energy left in kWh}"""
  result = {}
  if data is None or len(data) != 43:
    return result
  if 0 < data[31] <= 200:
    result['level'] = data[31] / 200
  if 500 <= _number(data, 25) <= 1000:
    result['health'] = _number(data, 25) / 10
  energy = _number(data, 28) * 2 / 1000
  # Some models leave it empty or use it for something else. A full battery holds 25 to 130 kWh.
  if electric and result.get('level', 0) >= .05 and 25 <= energy / result['level'] <= 130:
    result['energy'] = round(energy, 1)
  return result


def converter(data):
  """The 12 V battery: {charge in %, volts, amps (negative: it is drained), celsius}"""
  if data is None or len(data) < 25:
    return {}
  amps, charge, volts, celsius = _number(data, 18) / 100 - 327, data[20], _number(data, 21) / 1000 + 6, _number(data, 23) / 2 - 40
  if not (0 < charge <= 100 and 8 < volts < 16 and -200 < amps < 200 and -40 < celsius < 90):
    return {}
  return {'charge': charge, 'volts': round(volts, 1), 'amps': round(amps, 1), 'celsius': round(celsius)}


def tires(data, car):
  """{fl, fr, rl, rr: celsius}. A sensor that sleeps since the last drive tells nothing."""
  if data is None or len(data) not in (33, 29):  # a third layout of 20 bytes comes from both kinds of sensors
    return {}
  if len(data) == 33:
    places = {'fl': 4, 'fr': 9, 'rl': 14, 'rr': 19}
  else:
    places = {'fl': 4, 'fr': 8}
    # The longest name counts: the hybrid Santa Fe differs from the others
    known = max(((len(name), sides) for names, sides in ((LEFT_FIRST, ('rl', 'rr')), (RIGHT_FIRST, ('rr', 'rl'))) for name in names if car.startswith(name)),
                default=None)
    if known:
      places |= dict(zip(known[1], (12, 16), strict=True))
  return {wheel: data[at + 1] - 50 for wheel, at in places.items() if 50 <= data[at] < 255 and 10 <= data[at + 1] <= 150}


def cluster(data, fuel=True):
  """{odometer in km, fuel in l}"""
  result = {}
  if data is None or len(data) < 7:
    return result
  if fuel and 0 < data[4] < 250:
    result['fuel'] = data[4] / 2
  if len(data) >= 12:
    km, miles = _number(data, 6, 3), _number(data, 9, 3)
    odometer = km or round(miles * 1.609344)
    if 0 < odometer < 2_000_000:
      result['odometer'] = odometer
  return result


# What can be true
RANGES = {'level': (.005, 1.), 'health': (50., 100.), 'fuel_share': (.5, 100.), 'fuel': (.5, 200.), 'odometer': (1., 2e6),
          'charge': (1., 100.), 'volts': (8., 16.), 'amps': (-200., 200.), 'celsius': (-39., 90.)}
WHEELS = ('fl', 'fr', 'rl', 'rr')


def values(data, rows):
  """[(name, value)] of one answer, only what can be true."""
  result = []
  for row in rows:
    raw = data[row.start:row.start + row.size]
    if len(raw) < row.size or raw == b'\xff' * row.size and not row.signed:
      continue
    value = int.from_bytes(raw, 'big', signed=row.signed) * row.scale + row.add
    low, high = RANGES.get(row.name, RANGES['celsius'])
    if low <= value <= high:
      result.append((row.name, value))
  return result


def other_brands(answers, brand, kind):
  found, twelve, wheels, unsorted = {}, {}, {}, []
  for ecu, request, rows in brands.requests(brand, kind == 'electric'):
    data = answers.get((ecu, request))
    if data is None:
      continue
    if not unsorted:
      unsorted = [value for name, value in values(data, [row for row in rows if row.name == 'any'])]
    for name, value in values(data, [row for row in rows if row.name != 'any']):
      if name in WHEELS:
        wheels.setdefault(name, round(value))
      elif name in ('charge', 'volts', 'amps', 'celsius'):
        twelve.setdefault(name, round(value, 1))
      else:
        found.setdefault(name, round(value, 3 if name == 'level' else 1))
  if 'odometer' in found:
    found['odometer'] = round(found['odometer'])
  if unsorted:
    wheels = {'low': round(min(unsorted)), 'high': round(max(unsorted))}
  return {**found, **({'twelve': twelve} if twelve else {}), **({'tires': wheels} if wheels else {})}


def readings(answers, brand, kind, car):
  """Everything that could be read, without the names of what could not."""
  if brand != 'hyundai':
    return other_brands(answers, brand, kind)
  electric = kind == 'electric'
  twelve = converter(answers.get(CONVERTER)) or converter(answers.get(CONVERTER_NEW))
  wheels = tires(answers.get(TIRES), car)
  return {**battery(answers.get(BATTERY), electric), **({'twelve': twelve} if twelve else {}), **({'tires': wheels} if wheels else {}),
          **cluster(answers.get(CLUSTER), fuel=not electric)}
