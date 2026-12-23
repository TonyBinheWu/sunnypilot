import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.can_definitions import CanData
from openpilot.selfdrive.car import battery_level as battery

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
  def __init__(self, params, frames=()):
    self.params, self.frames, self.sent, self.waiting = params, [bytes.fromhex(f) for f in frames], [], []

  def send(self, messages):
    for message in messages:
      self.sent.append(message)
      assert self.params['ObdMultiplexingEnabled'] and not self.params.get_bool('FirmwareQueryDone')
      if message.dat[0] == 3:
        self.waiting += self.frames[:1]
      elif message.dat[0] >> 4 == 3:
        self.waiting += self.frames[1:]

  def receive(self, wait_for_one=False):
    frames, self.waiting = self.waiting, []
    noise = [CanData(0x7ec, b'\x03\x7f\x22\x31' + bytes(4), 0), CanData(0x1a0, bytes(8), 1)]
    return [[*noise, *(CanData(0x7ec, frame, 1) for frame in frames)]]


def ask(tmp_path, frames=(), name='KIA_EV6', params=None):
  params = Params() if params is None else params
  car, path = Car(params, frames), tmp_path / 'battery_level.json'
  level = battery.read_at_start(NS(carFingerprint=name), params, car.receive, car.send, path)
  assert not params.get_bool('ObdMultiplexingEnabled')
  return level, car, path


@pytest.mark.parametrize('charge,frames', RECORDED)
def test_recorded_answers(tmp_path, charge, frames):
  level, car, path = ask(tmp_path, frames.split())
  assert level == pytest.approx(charge) and battery.saved('KIA_EV6', path) == (True, level)
  assert battery.saved('KIA_EV9', path) == (False, None)
  # One read request and its flow control, the only frames ever sent. The panda's ELM327 mode requires 8 bytes.
  assert [(m.address, m.src, len(m.dat)) for m in car.sent] == [(0x7e4, 1, 8)] * 2
  assert car.sent[0].dat[:4] == b'\x03\x22\x01\x05' and car.sent[1].dat[0] == 0x30
  assert car.params.switches == [True, False]


@pytest.mark.parametrize('frames', [
  (), ('037F223100000000',), ('037F227800000000',), RECORDED[0][1].split()[:3], ('0462010500AAAAAA',),
  RECORDED[0][1].replace('2578', '2500').split(), RECORDED[0][1].replace('2578', '25FF').split()])
def test_no_usable_answer_replaces_the_previous_value(tmp_path, frames):
  ask(tmp_path, RECORDED[0][1].split())
  level, _, path = ask(tmp_path, frames)
  assert level is None and battery.saved('KIA_EV6', path) == (True, None)


def test_never_asked_after_startup_or_on_other_cars(tmp_path):
  for values in ({'name': 'KIA_EV9'}, {'name': 'HYUNDAI_SONATA'}, {'params': Params(FirmwareQueryDone=True)}):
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
  assert battery.read_at_start(NS(carFingerprint='KIA_EV6'), params, Car(params).receive, broken, tmp_path / 'x.json') is None
  assert params.switches == [True, False]


def test_damaged_file(tmp_path):
  path = tmp_path / 'battery_level.json'
  for text, expected in (('{', (False, None)), ('[]', (False, None)), (json.dumps({'car': 'KIA_EV6', 'level': 7}), (True, None))):
    path.write_text(text)
    assert battery.saved('KIA_EV6', path) == expected
