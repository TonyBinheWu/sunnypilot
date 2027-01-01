import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.spas import checksum
from opendbc.car.hyundai.values import HyundaiSafetyFlags
from openpilot.selfdrive.car import park_hold as ph


class Bench:
  """An EV6 in P whose computers answer 0.03 to 0.13 s after they were asked, as in the recordings, and go back 0.1 s after the last frame"""
  LATE = {'60': .03, 'f5': .03, 'brake': .04, 'brake_hold': .04, 'steering': .05, '2b5': .13}

  def __init__(self, root, flag=True, car='KIA_EV6'):
    cp = NS(carFingerprint=car, passive=False, safetyConfigs=[NS(safetyParam=int(HyundaiSafetyFlags.CANFD_PARK_STEER) if flag else 0)])
    self.root, self.hold = root, ph.ParkHold(cp, root)
    self.hold.started, self.t = 0., 100.
    self.cs = NS(canValid=True, canTimeout=False, gearShifter='park', standstill=True, vEgo=0., gasPressed=False, seatbeltUnlatched=False, doorOpen=False)
    self.sm = type('Sm', (dict,), {})(carControl=NS(latActive=False, enabled=False), selfdriveState=NS(enabled=False))
    self.sm.valid = self.sm.alive = dict.fromkeys(self.sm, True)
    self.torque, self.fault, self.state, self.lamp, self.deaf, self.stays, self.mute = 0, False, 3, False, set(), set(), set()
    self.asked = self.last = None
    self.sent = []

  def ask(self, action='start'):
    (self.root / 'request.json').write_text(json.dumps({'stamp': self.t, 'action': action}))

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def tick(self):
    self.t = round(self.t + .01, 3)
    if self.last is not None and self.t - self.last > .1:
      self.asked = None
    got = {n for n, late in self.LATE.items() if n not in self.deaf and self.asked is not None and self.t - self.asked >= late} | self.stays
    frames = {0xEA: bytearray(24), 0x175: bytearray(24), 0xF5: bytearray(32), 0x60: bytearray(32), 0x2B5: bytearray(32),
              0x165: bytearray(24), 0x16A: bytearray(32)}
    frames[0xEA][5], frames[0xEA][6] = (2 if 'steering' in got else 1) << 1, 0x40 if self.fault else 0
    frames[0xEA][10:12] = (self.torque + 4095).to_bytes(2, 'little')
    frames[0x175][17], frames[0x175][9] = 4 if 'brake' in got else 2, 16 if 'brake_hold' in got else 0
    frames[0xF5][24], frames[0x60][7], frames[0x2B5][5] = 4 if 'f5' in got else 2, int('60' in got), 64 if '2b5' in got else 0
    frames[0x165][11], frames[0x16A][15] = self.state << 2, 0x10 | self.state
    self.hold.observe([(0, [(a, bytes(d), 0) for a, d in frames.items() if a not in self.mute] + [(0x16A, bytes(32), 128)])], self.t)
    sends = self.hold.update(self.cs, self.sm, self.lamp, self.t)
    assert len(sends) <= 1
    for message in sends:
      assert message.address == 0x16A and message.src == 0 and int.from_bytes(message.dat[:2], 'little') == checksum(0x16A, message.dat)
      assert message.dat[15] in (4, 5) and not any(message.dat[2:15]) and not any(message.dat[16:])
      self.asked, self.last = self.asked or self.t, self.t
      self.sent.append((self.t, message.dat[15]))

  def run(self, seconds):
    for _ in range(round(seconds * 100)):
      self.tick()


@pytest.fixture
def bench(tmp_path):
  return Bench(tmp_path)


def test_it_asks_holds_and_says_who_answered(bench):
  bench.run(.5)
  assert not bench.sent  # nothing by itself
  bench.ask()
  bench.run(3)
  told = bench.told()
  assert told['reason'] == 'done' and not told['running'] and not told['left']
  assert all(told['answers'][name] == pytest.approx(late, abs=.03) for name, late in bench.LATE.items())
  asks = [t for t, state in bench.sent if state == 4]
  assert .14 <= asks[-1] - asks[0] <= .16 and bench.sent[-1][0] - bench.sent[0][0] <= ph.ASKS + ph.HOLDS
  count = len(bench.sent)
  bench.run(3)
  assert len(bench.sent) == count  # once


def test_who_stays_silent_and_who_does_not_go_back(bench):
  bench.deaf = {'brake', '2b5'}
  bench.ask()
  bench.run(3)
  told = bench.told()
  assert told['reason'] == 'done' and [n for n, t in told['answers'].items() if t is None] == ['brake', '2b5']
  bench.deaf = set(bench.LATE)
  bench.run(1)
  bench.ask()
  bench.run(4)
  assert bench.told()['reason'] == 'no_answer'
  bench.deaf = set()
  bench.ask()
  bench.run(.5)
  bench.stays = {'f5'}
  bench.run(4)
  assert bench.told()['reason'] == 'stays' and bench.told()['left'] == ['f5']
  bench.run(.1)
  bench.ask()  # an answer that is there already says nothing
  bench.run(.3)
  assert bench.told()['reason'] == 'parking'


CHANGES = [
  (lambda b: setattr(b.cs, 'gasPressed', True), 'gas'), (lambda b: setattr(b.cs, 'standstill', False), 'moving'),
  (lambda b: setattr(b.cs, 'vEgo', .1), 'moving'),
  (lambda b: setattr(b.cs, 'gearShifter', 'reverse'), 'not_park'), (lambda b: setattr(b.cs, 'seatbeltUnlatched', True), 'belt'),
  (lambda b: setattr(b.cs, 'doorOpen', True), 'door'), (lambda b: setattr(b.cs, 'canValid', False), 'can'),
  (lambda b: setattr(b.sm['carControl'], 'enabled', True), 'openpilot'), (lambda b: b.sm.valid.update(carControl=False), 'openpilot'),
  (lambda b: setattr(b, 'lamp', True), 'lamp'), (lambda b: setattr(b, 'state', 5), 'parking'), (lambda b: setattr(b, 'torque', -400), 'hands'),
  (lambda b: b.mute.add(0x16A), 'silent')]


@pytest.mark.parametrize('change,reason', CHANGES)
def test_what_ends_it_and_keeps_it_from_starting(bench, tmp_path, change, reason):
  bench.ask()
  bench.run(.6)
  assert bench.sent[-1][1] == 5
  change(bench)
  bench.run(.15)
  count = len(bench.sent)
  bench.run(3)
  assert len(bench.sent) == count and bench.told()['reason'] == reason
  (tmp_path / 'other').mkdir()
  other = Bench(tmp_path / 'other')
  change(other)
  other.run(.2)
  other.ask()
  other.run(1)
  assert not other.sent and other.told()['reason'] == reason


def test_stopped_by_the_driver_and_a_fault_that_stays(bench):
  bench.ask()
  bench.run(.5)
  bench.ask('stop')
  bench.run(3)
  assert bench.told()['reason'] == 'stopped'
  bench.ask()
  bench.run(.5)
  bench.fault = True
  bench.run(3)
  assert bench.told()['reason'] == 'fault'


@pytest.mark.parametrize('kw', [{'flag': False}, {'car': 'KIA_EV9'}])
def test_nothing_without_the_switch_or_in_another_car(tmp_path, kw):
  bench = Bench(tmp_path, **kw)
  bench.ask()
  bench.run(1)
  assert not bench.sent and not (tmp_path / 'state.json').exists()


def test_an_error_switches_it_off_and_never_gets_out(bench):
  bench.ask()
  bench.run(.3)
  del bench.cs.standstill
  bench.tick()
  assert not bench.hold.enabled
