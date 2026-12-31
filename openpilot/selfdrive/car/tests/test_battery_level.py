import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.can_definitions import CanData
from opendbc.car.hyundai.values import HyundaiFlags
from openpilot.selfdrive.car import battery_level as battery
from openpilot.selfdrive.car import car_health as health

# Answers recorded from cars (OBDb/Kia-EV6, CC BY-SA 4.0) and the charge the car displayed.
RECORDED = [
  (.60, '102E620105FFFB74 210F012C01012C13 221113101311136C 23346C3401005018 240003E88250F300 2578000000000000 260011131013AAAA'),
  (.295, '102E620105FFFB74 210F012C00012C0C 220C0C0D0C0D0C6C 233461620000500D 240003BA19232500 253B000000000000 26000C0C0D0CAAAA'),
  (1., '102E620105FFFB74 210F012C00012C03 2204030303030317 23AD616200005003 240003E8858B2500 25C8000000000000 260003030303AAAA'),
  (.565, '102E6201051FFB74 210F3C3C01063C0E 220E0E0E0E0E0E6B 234B6C3400005010 240003C001507900 2571000000000000 26000E0E0E0EAAAA'),
]


class Params(dict):
  """pandad confirms each switch of the OBD connection, unless it does not run."""
  pandad = True

  def __init__(self, **values):
    super().__init__(values)
    self.switches = []

  def get_bool(self, key):
    return bool(self.get(key))

  def put_bool(self, key, value):
    self[key] = value
    self.switches.append(value)
    if self.pandad:
      self['ObdMultiplexingChanged'] = True

  def remove(self, key):
    self.pop(key, None)


class Car:
  """The battery computer behind the OBD connection."""
  def __init__(self, params, frames=(), others=()):
    self.params, self.sent, self.waiting = params, [], []
    self.frames = {0x7e4: [bytes.fromhex(f) for f in frames], **{a: [bytes.fromhex(f) for f in text.split()] for a, text in dict(others).items()}}

  def send(self, messages):
    for message in messages:
      self.sent.append(message)
      assert self.params['ObdMultiplexingEnabled'] and not self.params.get_bool('FirmwareQueryDone')
      frames = self.frames.get(message.address, [])
      if message.dat[0] == 3:
        identifier = message.dat[2:4]
        asked = [f for f in frames if f[0] >> 4 and identifier not in f] == frames[1:] and frames and (identifier in frames[0] or frames[0][1] == 0x7f)
        self.waiting += [(message.address, f) for f in (frames[:1] if asked else [bytes.fromhex('037F223100000000')] if frames else [])]
      elif message.dat[0] >> 4 == 3:
        self.waiting += [(message.address, f) for f in frames[1:]]

  def receive(self, wait_for_one=False):
    frames, self.waiting = self.waiting, []
    noise = [CanData(0x7ec, b'\x03\x7f\x22\x31' + bytes(4), 0), CanData(0x1a0, bytes(8), 1)]
    return [[*noise, *(CanData(address + 8, frame, 1) for address, frame in frames)]]


EV, HYBRID = (int(getattr(HyundaiFlags, n)) for n in ('EV', 'HYBRID'))


def ask(tmp_path, frames=(), name='KIA_EV6', params=None, flags=EV, others=(), brand='hyundai'):
  params = Params() if params is None else params
  car, path = Car(params, frames, others), tmp_path / 'battery_level.json'
  level = battery.read_at_start(NS(carFingerprint=name, brand=brand, flags=flags), params, car.receive, car.send, path)
  assert not params.get_bool('ObdMultiplexingEnabled')
  return level, car, path


@pytest.mark.parametrize('charge,frames', RECORDED)
def test_recorded_answers(tmp_path, charge, frames):
  level, car, path = ask(tmp_path, frames.split())
  assert level == pytest.approx(charge) and battery.saved('KIA_EV6', path) == (True, level)
  assert battery.saved('KIA_EV9', path) == (False, None)
  # Read requests and their flow control, the only frames ever sent. The panda's ELM327 mode requires 8 bytes.
  assert all((m.src, len(m.dat)) == (1, 8) and (m.dat[:2] == b'\x03\x22' or m.dat[0] == 0x30) for m in car.sent)
  asked = [m.dat[:4] for m in car.sent if m.address == 0x7e4]
  assert asked[0] == b'\x03\x22\x01\x05' and len(asked) == 2 and asked[1][0] == 0x30
  assert car.params.switches == [True, False]


@pytest.mark.parametrize('frames', [
  (), ('037F223100000000',), ('037F227800000000',), RECORDED[0][1].split()[:3], ('0462010500AAAAAA',),
  RECORDED[0][1].replace('2578', '2500').split(), RECORDED[0][1].replace('2578', '25FF').split()])
def test_no_usable_answer_replaces_the_previous_value(tmp_path, frames):
  ask(tmp_path, RECORDED[0][1].split())
  level, _, path = ask(tmp_path, frames)
  assert level is None and battery.saved('KIA_EV6', path) == (True, None)


def test_never_asked_after_startup_or_on_other_cars(tmp_path):
  for values in ({'brand': 'toyota'}, {'brand': 'mock'}, {'params': Params(FirmwareQueryDone=True)}):
    _, car, path = ask(tmp_path, RECORDED[0][1].split(), **values)
    assert not car.sent and not car.params.switches and not path.exists()


def test_a_silent_pandad_or_a_failing_bus_does_not_stop_the_start(tmp_path, monkeypatch):
  monkeypatch.setattr(battery, 'SWITCH_SECONDS', .02)
  params = Params()
  params.pandad = False
  level, car, _ = ask(tmp_path, RECORDED[0][1].split(), params=params)
  assert level is None and not car.sent and params.switches == [True, False]

  def broken(_messages):
    raise RuntimeError('bus')
  params = Params()
  assert battery.read_at_start(NS(carFingerprint='KIA_EV6', brand='hyundai', flags=EV), params, Car(params).receive, broken, tmp_path / 'x.json') is None
  assert params.switches == [True, False]


def test_damaged_file(tmp_path):
  path = tmp_path / 'battery_level.json'
  for text, expected in (('{', (False, None)), ('[]', (False, None)), (json.dumps({'car': 'KIA_EV6', 'level': 7}), (True, None))):
    path.write_text(text)
    assert battery.saved('KIA_EV6', path) == expected


def split(data):
  """An answer as the car sends it."""
  data = bytes.fromhex(data)
  rows = [bytes([0x10 | len(data) >> 8, len(data) & 255]) + data[:6]]
  rows += [bytes([0x20 | (i // 7 + 1) & 15]) + data[6 + i:13 + i].ljust(7, b'\xaa') for i in range(0, len(data) - 6, 7)]
  return ' '.join(r.hex() for r in rows)


# Tires and odometer as recorded from other cars (OBDb, CC BY-SA 4.0)
NEW_TIRES, OLD_TIRES = ('62c00b' + t for t in ('ffffff80a73b010000a33a0100009e3b010000a23b010000ff93b993b993b993b9', 'ffffff808c2f04008b2f04008a2d04008c2c0400007b9d7b9d7b9d7b9d'))
MILES = '62b002d00000004db0000000008fd6'


def test_every_computer_is_asked_once_and_a_hybrid_not_for_its_12_volts(tmp_path):
  others = {0x7a0: split(NEW_TIRES), 0x7c6: split(MILES)}
  level, car, path = ask(tmp_path, RECORDED[0][1].split(), name='KIA_EV9', others=others)
  told = battery.details('KIA_EV9', path)
  assert level == pytest.approx(.6) and told['tires'] == {'fl': 9, 'fr': 8, 'rl': 9, 'rr': 9} and told['odometer'] == 59259
  assert told['health'] == 100. and 'fuel' not in told and 'twelve' not in told and battery.details('KIA_EV6', path) == {}
  _, car, path = ask(tmp_path, name='KIA_SORENTO', flags=0, others=others)
  assert {m.address for m in car.sent} == {0x7a0, 0x7c6} and battery.details('KIA_SORENTO', path)['fuel'] == 38.5
  _, car, _ = ask(tmp_path, name='KIA_K8', flags=HYBRID, others=others)
  assert {m.address for m in car.sent} == {0x7a0, 0x7c6, 0x7e4}


def test_a_car_that_never_answers_is_asked_less_often(tmp_path, monkeypatch):
  monkeypatch.setattr(battery, 'ANSWER_SECONDS', .02)
  asked = [bool(ask(tmp_path, name='KIA_CEED', flags=0)[1].sent) for _ in range(20)]
  assert asked == [i < 3 or i % 8 == 0 for i in range(20)]
  assert ask(tmp_path, name='KIA_K5', flags=0)[1].sent  # another car


def test_layouts_of_the_tires():
  old = bytes.fromhex(OLD_TIRES)[3:]
  assert health.tires(old, 'KIA_K7') == {'fl': -3, 'fr': -3, 'rr': -5, 'rl': -6}
  assert health.tires(old, 'HYUNDAI_SANTA_FE_HEV_2022')['rl'] == -5 and health.tires(old, 'HYUNDAI_SANTA_FE_2022')['rl'] == -6
  assert set(health.tires(old, 'SOMETHING_NEW')) == {'fl', 'fr'}
  assert health.tires(old[:-1], 'KIA_K7') == health.tires(None, '') == {}
  asleep = bytes.fromhex('ffffff80000000000200000000020000000002ae47010000ffffffffffffff93b900')
  assert health.tires(asleep[:33], 'KIA_EV6') == {'rr': 21}


def test_values_that_cannot_be_true_are_left_out():
  good = bytearray(25)
  good[18:25] = (32650).to_bytes(2, 'big') + bytes([81]) + (6900).to_bytes(2, 'big') + (130).to_bytes(2, 'big')
  assert health.converter(bytes(good)) == {'charge': 81, 'volts': 12.9, 'amps': -.5, 'celsius': 25}
  for at, value in ((20, 0), (20, 101), (21, 0), (18, 255)):
    bad = bytearray(good)
    bad[at] = value
    assert health.converter(bytes(bad)) == {}
  assert health.converter(None) == health.converter(bytes(10)) == health.battery(bytes(43)) == health.cluster(bytes(12)) == {}
  data = bytearray(43)
  data[31], data[28:30] = 200, (60000).to_bytes(2, 'big')  # 120 kWh
  assert health.battery(bytes(data)) == {'level': 1., 'energy': 120.} and health.battery(bytes(data), electric=False) == {'level': 1.}
  data[28:30] = bytes(2)
  assert health.battery(bytes(data)) == {'level': 1.}


def test_damaged_details(tmp_path):
  path = tmp_path / 'b.json'
  path.write_text(json.dumps({'car': 'A', 'health': 'x', 'energy': True, 'twelve': [1], 'tires': {'fl': 5, 'fr': None}, 'silent': 'x'}))
  assert battery.details('A', path) == {'tires': {'fl': 5}}
