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
    self.bus = 1

  def send(self, messages):
    for message in messages:
      self.sent.append(message)
      assert (message.src == 0 or self.params['ObdMultiplexingEnabled']) and not self.params.get_bool('FirmwareQueryDone')
      if message.src != self.bus:
        continue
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
    return [[*noise, *(CanData(address + 8, frame, self.bus) for address, frame in frames)]]


EV, HYBRID = (int(getattr(HyundaiFlags, n)) for n in ('EV', 'HYBRID'))


def ask(tmp_path, frames=(), name='KIA_EV6', params=None, flags=EV, others=(), brand='hyundai'):
  params = Params() if params is None else params
  car, path = Car(params, frames, others), tmp_path / 'battery_level.json'
  level = battery.read_at_start(NS(carFingerprint=name, brand=brand, flags=flags, transmissionType='automatic'), params, car.receive, car.send, path)
  assert not params.get_bool('ObdMultiplexingEnabled')
  return level, car, path


@pytest.mark.parametrize('charge,frames', RECORDED)
def test_recorded_answers(tmp_path, charge, frames):
  level, car, path = ask(tmp_path, frames.split())
  assert level == pytest.approx(charge) and battery.saved('KIA_EV6', path) == (True, level)
  assert battery.saved('KIA_EV9', path) == (False, None)
  # Read requests and their flow control, the only frames ever sent. The panda's ELM327 mode requires 8 bytes.
  # On the car's own bus only the questions of ask_body: read a value, or 'are you there'.
  assert all(len(m.dat) == 8 and (m.dat[:2] == b'\x03\x22' or m.dat[0] == 0x30 or (m.src, m.dat[:3]) == (0, b'\x02\x3e\x00')) for m in car.sent)
  assert {m.address for m in car.sent if m.src == 0} == {0x770, 0x7a0, 0x7a5, 0x7b1}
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
  for values in ({'brand': 'tesla'}, {'brand': 'mock'}, {'brand': ''}, {'params': Params(FirmwareQueryDone=True)}):
    _, car, path = ask(tmp_path, RECORDED[0][1].split(), **values)
    assert not car.sent and not car.params.switches and not path.exists()


def test_a_silent_pandad_or_a_failing_bus_does_not_stop_the_start(tmp_path, monkeypatch):
  monkeypatch.setattr(battery, 'SWITCH_SECONDS', .02)
  params = Params()
  params.pandad = False
  level, car, _ = ask(tmp_path, RECORDED[0][1].split(), params=params)
  assert level is None and not [m for m in car.sent if m.src == 1] and params.switches == [True, False]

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
  assert asked == [i < 4 or i % 9 == 0 for i in range(20)]
  assert ask(tmp_path, name='KIA_K5', flags=0)[1].sent  # another car


class Garage:
  """Any car: {(address, first byte or None, request): answer} on one bus, all others refuse."""
  def __init__(self, params, answers, bus):
    self.params, self.answers, self.bus, self.sent, self.waiting, self.rest = params, answers, bus, [], [], {}

  def send(self, messages):
    for m in messages:
      self.sent.append(m)
      assert len(m.dat) == 8 and (m.src == 0 or self.params['ObdMultiplexingEnabled'])
      ecu = next((e for e, _ in self.answers if e.tx == m.address and (e.sub is None or m.dat[0] == e.sub)), None)
      if m.src != self.bus or ecu is None:
        continue
      head, dat = (b'', m.dat) if ecu.sub is None else (m.dat[:1], m.dat[1:])
      if dat[0] >> 4 == 3:
        self.waiting += self.rest.pop(ecu)
        continue
      request = dat[1:1 + dat[0]].hex()
      data = self.answers.get((ecu, request))
      data = bytes.fromhex('7f2231') if data is None else bytes([int(request[:2], 16) + 0x40]) + bytes.fromhex(request[2:] + data)
      room = 7 - len(head)
      frames = [bytes([len(data)]) + data] if len(data) <= room else [bytes([0x10, len(data)]) + data[:room - 1]] + [
        bytes([0x20 | (i // room + 1) & 15]) + data[room - 1 + i:2 * room - 1 + i] for i in range(0, len(data) - room + 1, room)]
      frames = [CanData(ecu.rx, (head + f).ljust(8, b'\0'), self.bus) for f in frames]
      self.waiting += frames[:1]
      self.rest[ecu] = frames[1:]

  def receive(self, wait_for_one=False):
    frames, self.waiting = self.waiting, []
    return [[CanData(0x758, b'\x6d\x03\x7f\x22\x31\0\0\0', self.bus), *frames]]


def drive(tmp_path, brand, answers, bus, transmission='automatic', name='A'):
  params = Params()
  car, path = Garage(params, answers, bus), tmp_path / 'b.json'
  level = battery.read_at_start(NS(carFingerprint=name, brand=brand, flags=0, transmissionType=transmission), params, car.receive, car.send, path)
  assert not params.get_bool('ObdMultiplexingEnabled')
  return level, battery.details(name, path), car


# As recorded from cars of these brands (OBDb, CC BY-SA 4.0), without the repeated request
B = health.brands
OTHERS = {
  'toyota': (0, {(B.ecu(0x7c0), '221022'): '0c8a', (B.TOYOTA_TIRES, '2116'): '3b3d3c3a00', (B.TOYOTA_POWER, '221f42'): '3139', (B.ENGINE, '01a6'): '0009fbf1'},
             {'fuel': 32.1, 'odometer': 65432, 'twelve': {'volts': 12.6}, 'tires': {'low': 18, 'high': 21}}),
  'honda': (1, {(B.long(0x60), '227029'): '8ffc00' + '00' * 4 + '02000001f3033f1b26', (B.long(0x26), '226001'): 'ff' * 8 + '00' * 16 + '1514fe13'},
            {'fuel': 8.3, 'tires': {'fr': 21, 'fl': 20, 'rr': -2, 'rl': 19}}),
  'ford': (0, {(B.FORD_BODY, '224028'): '51', (B.FORD_BODY, '22402a'): '80', (B.ENGINE, '22f42f'): '80', (B.ENGINE, '22dd01'): '00c350'},
           {'fuel_share': 50.2, 'odometer': 50000, 'twelve': {'charge': 81, 'volts': 12.4}}),
  'volkswagen': (1, {(B.ecu(0x710, 0x6a), '222af7'): '2134fffffe0cff5a3a3a', (B.ecu(0x714, 0x6a), '2222b8'): '02faf080'},
                 {'odometer': 50000, 'twelve': {'charge': 90, 'volts': 12.5, 'amps': -.5, 'celsius': 18}}),
  'chrysler': (0, {(B.ENGINE, '22043b'): '1000', (B.ENGINE, '012f'): '40'}, {'odometer': 54001, 'fuel_share': 25.1}),
}


@pytest.mark.parametrize('brand', OTHERS)
def test_other_brands(tmp_path, brand):
  bus, answers, expected = OTHERS[brand]
  level, told, car = drive(tmp_path, brand, answers, bus)
  assert level is None and told == expected
  asked = [(m.address, m.dat) for m in car.sent if m.dat[0] != 0x30 and m.dat[1] != 0x30]
  assert len(asked) == len(set(asked)) and {m.src for m in car.sent} == {bus}
  assert all((dat[1] if address != 0x750 else dat[2]) in (0x01, 0x21, 0x22) for address, dat in asked)  # reading only


def test_the_other_way_into_the_car_is_tried_next_and_then_kept(tmp_path):
  _, answers, expected = OTHERS['ford']
  told = [drive(tmp_path, 'ford', answers, bus=1) for _ in range(3)]
  assert [t[1] for t in told] == [{}, expected, expected] and [{m.src for m in t[2].sent} for t in told] == [{0}, {1}, {1}]


def test_an_electric_car_has_no_tank(tmp_path):
  level, told, car = drive(tmp_path, 'gm', {(B.BATTERY, '228334'): 'cc'}, 0, 'direct')
  assert level == .8 and told == {} and 0x7e0 not in {m.address for m in car.sent}


def test_a_computer_that_asks_for_time_and_one_that_breaks_off(tmp_path):
  waited, now = [], [0.]
  frames = iter([[bytes.fromhex('037f017800000000')], [], [bytes.fromhex('03412f8000000000')], [bytes.fromhex('1006412f80000000')], [bytes.fromhex('2500000000000000')]])

  def receive(wait_for_one=False):
    now[0] += .02
    return [[CanData(0x7e8, f, 0) for f in next(frames, [])]] if wait_for_one else []
  assert health.ask(waited.extend, receive, 0, B.COMMON_REQUESTS, .1, 1., clock=lambda: now[0]) == {(B.ENGINE, '012f'): b'\x80'}
  assert now[0] < .3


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


class Ev6:
  """Only the listed computers can be reached on the car's own bus: {address: {request: answer}}"""
  def __init__(self, answers):
    self.answers, self.sent, self.waiting = answers, [], []

  def send(self, messages):
    for m in messages:
      self.sent.append((m.address, bytes(m.dat)))
      assert m.src == 0 and m.dat[1] in (0x22, 0x3e), 'questions only'
      reply = self.answers.get(m.address, {}).get(m.dat[1:1 + m.dat[0]].hex())
      if reply:
        self.waiting.append(CanData(m.address + 8, bytes.fromhex(reply), 0))

  def receive(self, wait_for_one=False):
    out, self.waiting = self.waiting, []
    return [out]


def body_start(path, answers, name='KIA_EV6'):
  car = Ev6(answers)
  before = json.loads(path.read_text()) if path.exists() else {}
  found = battery.ask_body(name, before, car.receive, car.send)
  path.write_text(json.dumps({'car': name, **found}))
  return car, battery.body_answers(name, path)


def test_the_body_computer_of_an_ev6_is_asked_even_if_nothing_else_answers(tmp_path, monkeypatch):
  monkeypatch.setattr(battery, 'ANSWER_SECONDS', .01)
  path = tmp_path / 'level.json'
  path.write_text(json.dumps({'car': 'KIA_EV6', 'silent': 25}))  # as it was on Tony's device
  starts = [body_start(path, {0x7b1: {'3e00': '027e000000000000'}}) for _ in range(20)]
  assert starts[0][1] == {'770': None, '7a0': None, '7a5': None, '7b1': '7e00'}
  assert [bool(car.sent) for car, _ in starts] == [i < 8 or i in (9, 18) for i in range(20)]
  assert starts[8][1] is None  # not asked is another thing than no answer
  car, said = body_start(tmp_path / 'other.json', {}, name='KIA_EV9')
  assert not car.sent and said is None


def test_a_refusal_shows_that_it_is_there(tmp_path, monkeypatch):
  monkeypatch.setattr(battery, 'ANSWER_SECONDS', .01)
  path = tmp_path / 'level.json'
  for _ in range(12):
    car, said = body_start(path, {0x770: {'22bc03': '037f223100000000', '22bc04': '037f223100000000', '3e00': '027e000000000000'}})
    assert said['770'] == '7f2231' and len(car.sent) >= 6
  assert json.loads(path.read_text())['body']['tries'] == 0
