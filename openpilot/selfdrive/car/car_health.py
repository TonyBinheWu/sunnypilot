"""What a Hyundai, Kia or Genesis answers to a few read requests, taken apart and checked. See battery_level.py for when they are sent.

The computers of these cars answer in the same way in all models. Where there are several layouts, the length of the answer tells which one it is.
The requests and layouts are from OBDb (https://github.com/OBDb, CC BY-SA 4.0, changed: only a few values, chosen by length) and were compared
with the answers recorded there. A value that cannot be true is left out, never guessed.
"""
from opendbc.car.isotp_parallel_query import IsoTpParallelQuery

BATTERY, CONVERTER, CONVERTER_NEW, TIRES, CLUSTER = (0x7e4, 0x0105), (0x7e5, 0xe011), (0x7e5, 0xe101), (0x7a0, 0xc00b), (0x7c6, 0xb002)
# Rear wheels in the older layout: which side comes first is not the same everywhere. Not listed: only the front is told.
RIGHT_FIRST = ('GENESIS_G70', 'HYUNDAI_IONIQ_EV', 'HYUNDAI_IONIQ_HEV', 'HYUNDAI_IONIQ_PHEV', 'HYUNDAI_PALISADE', 'HYUNDAI_SANTA_FE', 'HYUNDAI_VELOSTER',
               'KIA_K7', 'KIA_FORTE', 'KIA_NIRO_PHEV', 'KIA_NIRO_HEV_2021', 'KIA_STINGER')
LEFT_FIRST = ('HYUNDAI_ELANTRA', 'HYUNDAI_KONA', 'HYUNDAI_SANTA_FE_HEV', 'KIA_CEED', 'KIA_NIRO_EV', 'KIA_OPTIMA')


def requests(kind):
  """kind: 'electric', 'hybrid' or anything else."""
  return (*((BATTERY, CONVERTER) if kind == 'electric' else (BATTERY,) if kind == 'hybrid' else ()), TIRES, CLUSTER)


class _Query(IsoTpParallelQuery):
  """One read request to each computer, all at the same time."""
  def __init__(self, can_send, can_recv, bus, asked, pending):
    self.asked = {address: b'\x22' + identifier.to_bytes(2, 'big') for address, identifier in asked}
    super().__init__(can_send, can_recv, bus, list(self.asked), [b'\x22'], [b'\x62'], response_pending_timeout=pending)

  def _create_isotp_msg(self, tx_addr, sub_addr, rx_addr):
    message, request = super()._create_isotp_msg(tx_addr, sub_addr, rx_addr), self.asked[tx_addr]
    send = message.send
    message.send = lambda _dat, setup_only=False: send(request, setup_only=setup_only)
    return message


def ask(can_send, can_recv, bus, asked, answer_seconds, total_seconds):
  """{(address, identifier): the answer after the identifier}"""
  answers = _Query(can_send, can_recv, bus, asked, answer_seconds).get_data(answer_seconds, total_seconds)
  result = {}
  for address, identifier in asked:
    data = answers.get((address, None))
    if data is not None and data[:2] == identifier.to_bytes(2, 'big'):
      result[address, identifier] = data[2:]
  return result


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


def readings(answers, kind, car):
  """Everything that could be read, without the names of what could not."""
  electric = kind == 'electric'
  twelve = converter(answers.get(CONVERTER)) or converter(answers.get(CONVERTER_NEW))
  wheels = tires(answers.get(TIRES), car)
  return {**battery(answers.get(BATTERY), electric), **({'twelve': twelve} if twelve else {}), **({'tires': wheels} if wheels else {}),
          **cluster(answers.get(CLUSTER), fuel=not electric)}
