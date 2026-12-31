"""The same read requests for the other brands: whom to ask, and where a value is in the answer. See car_health.py.

From OBDb (https://github.com/OBDb, CC BY-SA 4.0, changed: a selection, one table for all models of a brand).
Only requests that several models answer alike are here. Values are checked afterwards, the first plausible one counts.
"""
from typing import NamedTuple


class Ecu(NamedTuple):
  tx: int
  rx: int
  sub: int | None = None


class Value(NamedTuple):
  name: str
  start: int = 0        # byte after the repeated request
  size: int = 1
  scale: float = 1.
  add: float = 0.
  signed: bool = False


def ecu(tx, offset=8, sub=None):
  return Ecu(tx, tx + offset, sub)


def long(address):
  return Ecu(0x18da00f1 | address << 8, 0x18daf100 | address)


MILE = 1.609344
SHARE = 100 / 255
ENGINE = ecu(0x7e0)
# Asked in all cars with an engine: the tank and the distance as every OBD tester reads them
COMMON = ((ENGINE, '012f', (Value('fuel_share', scale=SHARE),)), (ENGINE, '01a6', (Value('odometer', size=4, scale=.1),)))
COMMON_REQUESTS = tuple(row[:2] for row in COMMON)
FORD_BODY, TOYOTA_POWER, TOYOTA_TIRES = ecu(0x726), ecu(0x7d2), ecu(0x750, sub=0x2a)
UNSORTED = tuple(Value('any', i, add=-40.) for i in range(4))  # in the order of the sensors, not of the wheels

# brand: (ECU, request, values)
TABLE = {
  'toyota': (
    (ecu(0x7c0), '221022', (Value('fuel', size=2, scale=.01),)),
    (TOYOTA_POWER, '221f42', (Value('volts', size=2, scale=.001),)),
    (TOYOTA_POWER, '221fa6', (Value('odometer', size=4, scale=.1),)),
    (TOYOTA_TIRES, '2116', UNSORTED),
    (TOYOTA_TIRES, '221004', UNSORTED),
    (ENGINE, '2128', (Value('odometer', size=3),)),
  ),
  'honda': (
    (long(0x60), '227029', (Value('fuel', 12, 2, .01),)),
    (long(0x60), '227022', (Value('odometer', 6, 3, MILE),)),
    (long(0x10), '222660', (Value('odometer', 43, 3),)),
    (long(0x26), '226001', tuple(Value(w, 24 + i, signed=True) for i, w in enumerate(('fr', 'fl', 'rr', 'rl')))),
  ),
  'ford': (
    (FORD_BODY, '224028', (Value('charge'),)),
    (FORD_BODY, '22402a', (Value('volts', scale=.05, add=6.),)),
    (ENGINE, '22f42f', (Value('fuel_share', scale=SHARE),)),
    (ENGINE, '22dd01', (Value('odometer', size=3),)),
  ),
  'mazda': (
    (ENGINE, '22f42f', (Value('fuel_share', scale=SHARE),)),
    (ENGINE, '22dd01', (Value('odometer', size=3),)),
    (ENGINE, '224028', (Value('charge'),)),
  ),
  'nissan': ((ENGINE, '221114', (Value('fuel_share', scale=SHARE),)),),  # its odometer comes in km or miles without telling which
  'subaru': (
    (ENGINE, '22002f', (Value('fuel_share', scale=SHARE),)),
    (ENGINE, '2210e5', (Value('odometer', size=2, scale=2.),)),
  ),
  'gm': ((long(0x40), '22448f', (Value('odometer', size=4, scale=1 / 64),)),),
  'chrysler': (
    (ENGINE, '220227', (Value('fuel_share', scale=SHARE),)),
    (ENGINE, '2203bc', (Value('odometer', size=4, scale=.001),)),
    (ENGINE, '22043b', (Value('odometer', size=2, scale=8.192 * MILE),)),
  ),
  'psa': (
    (ecu(0x6a8, -0x20), '22d467', (Value('charge', size=2, scale=1 / 16),)),
    (ecu(0x6a8, -0x20), '22d78a', (Value('volts', size=2, scale=1 / 128),)),
    (ecu(0x6a9, -0x20), '22d802', (Value('odometer', size=3),)),
  ),
  'volkswagen': (
    (ecu(0x710, 0x6a), '222af7', (Value('charge', 7), Value('volts', 0, 2, .001, 4.), Value('amps', 2, 4, .001, signed=True), Value('celsius', 8, add=-40.))),
    (ecu(0x710, 0x6a), '222a0c', (Value('charge'),)),
    (ecu(0x714, 0x6a), '2222b8', (Value('odometer', size=4, scale=.001),)),
    (ENGINE, '2214b4', (Value('fuel', size=2, scale=.01),)),
    (ENGINE, '2210e0', (Value('odometer', size=4),)),
  ),
}
# Added in cars that only drive electrically. Without an engine COMMON is left out.
BATTERY = ecu(0x7e4)
ELECTRIC = {
  'ford': ((BATTERY, '224845', (Value('level', scale=.005),)), (BATTERY, '22490c', (Value('health', scale=.5),))),
  'gm': ((BATTERY, '228334', (Value('level', scale=1 / 255),)),),
  'psa': ((ecu(0x6b4, -0x20), '22d810', (Value('level', size=2, scale=1 / 51200),)),),
  'volkswagen': ((ecu(0x7e5), '22f45b', (Value('level', scale=1 / 255),)),),
}
# These are asked at the OBD connector first, the others where the device is connected anyway. Without an answer the next start tries the other way.
AT_OBD = ('hyundai', 'honda', 'volkswagen')


def requests(brand, electric):
  if electric:
    engine = [row for row in TABLE.get(brand, ()) if row[0] is not ENGINE]
    return (*ELECTRIC.get(brand, ()), *engine)
  return (*TABLE[brand], *COMMON) if brand in TABLE else ()
