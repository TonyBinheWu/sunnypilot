"""The test in P that asks the parking computer to be quiet: this side, the real Panda code and a simple computer together."""
import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.values import HyundaiSafetyFlags
from opendbc.safety.tests.test_hyundai_park_hold import Car as PandaCar
from openpilot.selfdrive.car import park_probe as pp

OPENS, ALL, SEND = '065003001901f400', '0268030000000000', '0268010000000000'


class Bench:
  """answers: what the computer says to a request, (s later, message) each. quiets: the requests that it really follows"""
  def __init__(self, root, answers=None, quiets=('032803', '032801')):
    cp = NS(carFingerprint='KIA_EV6', passive=False, safetyConfigs=[NS(safetyParam=int(HyundaiSafetyFlags.CANFD_PARK_STEER))])
    self.car, self.root, self.quiets, self.stored = PandaCar(), root, quiets, {}
    self.answers = {'021003': [(.03, OPENS)], '032803': [(.03, ALL)], '032801': [(.03, SEND)], '032800': [(.03, '0268000000000000')]} | (answers or {})
    self.probe = pp.ParkProbe(cp, NS(put_int_nonblocking=self.stored.__setitem__), root)
    self.probe.started, self.t = 0., 100.
    self.cs = NS(canValid=True, canTimeout=False, gearShifter='park', standstill=True, vEgo=0., gasPressed=False, seatbeltUnlatched=False, doorOpen=False)
    self.sm = type('Sm', (dict,), {})(carControl=NS(latActive=False, enabled=False), selfdriveState=NS(enabled=False))
    self.sm.valid = self.sm.alive = dict.fromkeys(self.sm, True)
    self.muted, self.most, self.heard_us, self.late, self.asked, self.dead = None, 0., -1e9, [], [], False

  def press(self, action='start'):
    (self.root / 'request.json').write_text(json.dumps({'stamp': self.t, 'action': action}))

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def tick(self):
    self.t = round(self.t + .02, 3)
    if self.muted is None:
      assert self.car.cycle() == (None, None)  # nothing of ours goes out behind the stock messages
    else:
      self.car.advance(20000)
      self.car.n = (self.car.n + 1) % 256
      self.car.body()
      self.most = max(self.most, self.t - self.muted)
      if self.t - self.heard_us > 5 and not self.dead:
        self.muted = None  # by itself
    frames = {0xEA: bytearray(24), 0x175: bytearray(24), 0xF5: bytearray(32), 0x60: bytearray(32), 0x2B5: bytearray(32)}
    frames[0xEA][10:12] = (4095).to_bytes(2, 'little')
    if self.muted is None:
      frames[0x165], frames[0x16A] = bytearray(24), bytearray(32)
      frames[0x165][11], frames[0x16A][15] = 3 << 2, 3
    due = [bytes.fromhex(d) for at, d in self.late if at <= self.t]
    self.late = [x for x in self.late if x[0] > self.t]
    self.probe.observe([(0, [(a, bytes(d), 0) for a, d in frames.items()] + [(0x7B9, d, 0) for d in due])], self.t)
    for address, data, _ in self.probe.update(self.cs, self.sm, False, self.t):
      assert address == 0x7B1 and self.car.ask(address, data), data.hex()
      said = data[:3].hex()
      self.asked.append(said)
      self.heard_us = self.t
      self.late += [(self.t + after, d) for after, d in self.answers.get(said, [])]
      if said in self.quiets:
        self.muted = self.t
      elif said in ('032800', '021001') and not self.dead:
        self.muted = None

  def run(self, seconds):
    for _ in range(round(seconds * 50)):
      self.tick()
    return self

  def finish(self):
    for _ in range(50 * 20):
      self.tick()
      if self.probe.phase is None:
        return self.told()
    raise AssertionError('it does not end')

  def test(self):
    self.run(.3)
    self.press()
    self.run(.14)  # until the request was read
    return self.finish()


BACK = ['032800', '021001']


def test_it_goes_quiet_for_less_than_a_second_and_comes_back(tmp_path):
  bench = Bench(tmp_path)
  told = bench.test()
  assert told['reason'] == 'quiet' and told['way'] == 'all' and bench.asked == ['021003', '032803', *BACK]
  assert bench.most < .9 and bench.muted is None and bench.stored == {'PhoneParkAhead': 0}
  assert told['said'][:2] == ['5003001901f4', '6803']


def test_not_again_right_away(tmp_path):
  bench = Bench(tmp_path)
  assert bench.test()['reason'] == 'quiet' and bench.test()['reason'] == 'too_soon' and len(bench.asked) == 4
  assert bench.run(19).test()['reason'] == 'quiet' and len(bench.asked) == 8


def test_please_wait_is_no_refusal(tmp_path):
  bench = Bench(tmp_path, {'021003': [(.03, '037f107800000000'), (1.2, OPENS)], '032803': [(.03, '037f287800000000'), (.9, ALL)]})
  assert bench.test()['reason'] == 'quiet' and bench.asked == ['021003', '032803', *BACK]


def test_the_second_way_when_the_first_is_refused_or_changes_nothing(tmp_path):
  bench = Bench(tmp_path, {'032803': [(.03, '037f281200000000')]}, quiets=('032801',))
  told = bench.test()
  assert told['reason'] == 'quiet' and told['way'] == 'send' and bench.asked == ['021003', '032803', '032801', *BACK]
  (tmp_path / 'b').mkdir()
  bench = Bench(tmp_path / 'b', quiets=('032801',))
  assert bench.test()['way'] == 'send'


@pytest.mark.parametrize('answers,reason,code,asked', [
  ({'021003': [(.03, '037f102200000000')]}, 'refused', 0x22, ['021003']),
  ({'021003': []}, 'no_answer', None, ['021003']),
  ({'032803': [(.03, '037f283300000000')], '032801': [(.03, '037f283300000000')]}, 'refused', 0x33, ['021003', '032803', '032801']),
])
def test_what_it_says_is_told(tmp_path, answers, reason, code, asked):
  bench = Bench(tmp_path, answers, quiets=())
  told = bench.test()
  assert told['reason'] == reason and told['refused'] == code and bench.asked == asked + BACK


def test_it_says_yes_and_goes_on(tmp_path):
  assert Bench(tmp_path, quiets=()).test()['reason'] == 'goes_on'


def test_a_computer_that_does_not_come_back_is_told(tmp_path):
  bench = Bench(tmp_path)
  bench.dead = True
  assert bench.test()['reason'] == 'stays'


@pytest.mark.parametrize('name,value,reason', [('gearShifter', 'drive', 'not_park'), ('standstill', False, 'moving'), ('canValid', False, 'can')])
def test_it_gives_the_computer_back_at_once(tmp_path, name, value, reason):
  bench = Bench(tmp_path).run(.3)
  bench.press()
  while bench.muted is None:
    bench.tick()
  setattr(bench.cs, name, value)
  bench.run(.2)
  assert bench.muted is None and bench.finish()['reason'] == reason


@pytest.mark.parametrize('name,value,reason', [('doorOpen', True, 'door'), ('seatbeltUnlatched', True, 'belt'), ('gearShifter', 'drive', 'not_park')])
def test_it_does_not_begin(tmp_path, name, value, reason):
  bench = Bench(tmp_path)
  setattr(bench.cs, name, value)
  assert bench.test()['reason'] == reason and not bench.asked


def test_stopped_by_the_driver(tmp_path):
  bench = Bench(tmp_path, {'021003': [(.03, '037f107800000000')]}).run(.3)
  bench.press()
  bench.run(.5)
  bench.press('stop')
  assert bench.finish()['reason'] == 'stopped' and bench.asked == ['021003', *BACK]
