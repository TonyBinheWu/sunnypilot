"""Locks and the tailgate: this side, the real Panda code and a simple body computer together. And what the car's messages mean."""
import json
from types import SimpleNamespace as NS

import pytest

from opendbc.safety.tests.test_hyundai_body import BODY, Car as PandaCar
from openpilot.selfdrive.car import body_control as bc, body_state as bs

UNLOCKED, LOCKED = {0x411: 1 << 22 | 1 << 28 | 1 << 30, 0x414: 1 << 37}, {0x411: 0, 0x414: 0}


class Bench:
  def __init__(self, root, answers=None, works=True):
    cp = NS(carFingerprint='KIA_EV6', passive=False, safetyConfigs=[NS(safetyParam=BODY)])
    self.car, self.root, self.works, self.sent, self.late, self.t = PandaCar(), root, works, [], [], 100.
    self.body = {**UNLOCKED, 0x401: 1 << 20, 0x3A6: 0}
    self.answers = {'1003': '065003003201f400', '2fbc1003': '046fbc1003000000', '2fbc1103': '046fbc1103000000', '2fbc0903': '046fbc0903000000',
                    '2fbc1000': '046fbc1000000000', '2fbc1100': '046fbc1100000000', '2fbc0900': '046fbc0900000000',
                    '1001': '0250010000000000'} | (answers or {})
    self.state = bs.BodyState(cp, root / 'shown.json', clock=lambda: self.t)
    self.control = bc.BodyControl(cp, self.state, root)
    self.control.started = 0.
    self.cs = NS(canValid=True, canTimeout=False, gearShifter='park', standstill=True, vEgo=0., gasPressed=False)
    self.sm = type('Sm', (dict,), {})(carControl=NS(latActive=False, enabled=False), selfdriveState=NS(enabled=False))
    self.sm.valid = self.sm.alive = dict.fromkeys(self.sm, True)

  def press(self, action):
    (self.root / 'request.json').write_text(json.dumps({'stamp': self.t, 'action': action}))

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def run(self, seconds):
    for _ in range(round(seconds * 50)):
      self.t = round(self.t + .02, 3)
      self.car.cycle()
      due, self.late = [d for at, d in self.late if at <= self.t], [x for x in self.late if x[0] > self.t]
      frames = [(a, v.to_bytes(8, 'little'), 0) for a, v in self.body.items()] + [(bc.RESPONSE, bytes.fromhex(d), 0) for d in due]
      self.state.observe([(0, frames)], self.t)
      self.control.observe([(0, frames)], self.t)
      for address, data, bus in self.control.update(self.cs, self.sm, self.t):
        assert bus == 0 and self.car.ask(address, data), data.hex()  # the Panda lets all of it out
        said = data[1:1 + data[0]].hex()
        self.sent.append(said)
        if self.answers.get(said):
          self.late.append((self.t + .03, self.answers[said]))
        if self.works and said in ('2fbc1003', '2fbc1103'):
          self.body |= LOCKED if said == '2fbc1003' else UNLOCKED
        elif self.works and said == '2fbc0903':
          self.body[0x3A6] = 1 << 38


@pytest.mark.parametrize('action,did', [('lock', '10'), ('unlock', '11'), ('tailgate', '09')])
def test_it_is_done_and_everything_is_given_back(tmp_path, action, did):
  b = Bench(tmp_path)
  b.body |= UNLOCKED if action != 'unlock' else LOCKED
  b.run(.1)
  b.press(action)
  b.run(3)
  assert b.sent == ['1003', f'2fbc{did}03', f'2fbc{did}00', '1001']
  assert b.told()['reason'] == 'done' and b.told()['running'] is False and b.told()['said'][:2] == ['5003003201f4', f'6fbc{did}03']
  b.press(action)
  b.run(.2)
  assert b.told()['reason'] in (None, 'done')  # two seconds have passed


@pytest.mark.parametrize('answers,works,reason,sent', [
  ({'1003': '037f102200000000'}, True, 'refused', ['1003', '1001']),
  ({'2fbc1103': '037f2f3300000000'}, False, 'refused', ['1003', '2fbc1103', '1001']),
  ({'1003': None}, True, 'no_answer', ['1003', '1001']),
  ({'2fbc1103': None}, False, 'no_answer', ['1003', '2fbc1103', '2fbc1100', '1001']),
  ({}, False, 'no_change', ['1003', '2fbc1103', '2fbc1100', '1001'])])
def test_what_it_says_when_it_does_not_work(tmp_path, answers, works, reason, sent):
  b = Bench(tmp_path, answers, works)
  b.body |= LOCKED
  b.run(.1)
  b.press('unlock')
  b.run(4)
  assert (b.told()['reason'], b.sent) == (reason, sent)


def test_it_stops_when_the_car_is_not_in_p_any_more(tmp_path):
  b = Bench(tmp_path, works=False)
  b.cs.gearShifter = 'drive'
  b.press('lock')
  b.run(.3)
  assert b.sent == [] and b.told()['reason'] == 'not_park'
  b.cs.gearShifter = 'park'
  b.press('tailgate')
  b.run(.3)
  b.cs.gearShifter = 'reverse'
  b.run(1)
  assert b.sent == ['1003', '2fbc0903', '2fbc0900', '1001'] and b.told()['reason'] == 'not_park'


def test_old_unknown_and_broken_requests_do_nothing(tmp_path):
  b = Bench(tmp_path)
  for value in ({'stamp': 90., 'action': 'unlock'}, {'stamp': 100., 'action': 'horn'}, {'stamp': '1', 'action': 'lock'}, [], {'stamp': 200., 'action': 'lock'}):
    (tmp_path / 'request.json').write_text(json.dumps(value))
    b.run(.3)
  assert b.sent == []


def test_other_cars_and_other_switches():
  for name, param, passive in (('KIA_EV9', BODY, False), ('KIA_EV6', BODY & ~256, False), ('KIA_EV6', BODY, True)):
    assert not bc.available(NS(carFingerprint=name, passive=passive, safetyConfigs=[NS(safetyParam=param)]))
  assert not bc.available(NS(carFingerprint='KIA_EV6', passive=False, safetyConfigs=[]))


def test_what_the_messages_mean(tmp_path):
  assert bs.read({}) == {'locked': None, 'tailgate': None, 'mirrors': None, 'doors': dict.fromkeys(bs.DOORS)}
  assert bs.read({**LOCKED, 0x401: 1 << 20, 0x3A6: 0}) == {'locked': True, 'tailgate': 'closed', 'mirrors': 'open', 'doors': dict.fromkeys(bs.DOORS, False)}
  assert bs.read({0x411: 1 << 28 | 1 << 52, 0x414: 1 << 20, 0x401: 1 << 18}) == {
    'locked': False, 'tailgate': 'open', 'mirrors': 'folded', 'doors': {'fl': False, 'fr': False, 'rl': True, 'rr': False}}
  # one door alone counts
  assert all(bs.read({0x411: a, 0x414: b})['locked'] is False for a, b in ((1 << 22, 0), (1 << 30, 0), (0, 1 << 37)))


def drive(path, every, seconds, quiet=()):
  """Each message at its own pace until t=10, then nothing, or only one of them missing. What the file says at the end."""
  now = 0.
  state = bs.BodyState(NS(carFingerprint='KIA_EV6'), path, clock=lambda: now)
  for i in range(round(seconds * 100)):
    now = i / 100
    frames = [(a, {**LOCKED, 0x401: 1 << 20, 0x3A6: 0}[a].to_bytes(8, 'little'), 0) for a, gap in every.items()
              if i % gap == 0 and (now <= 10 or quiet and a not in quiet)]
    state.observe([(0, frames)], now)
  return json.loads(path.read_text())


def test_a_car_that_fell_asleep_keeps_its_last_state_and_time(tmp_path):
  known = {'locked': True, 'tailgate': 'closed', 'mirrors': 'open', 'doors': dict.fromkeys(bs.DOORS, False)}
  every = {0x411: 20, 0x401: 20, 0x414: 10, 0x3A6: 10}
  for seconds in (10.5, 11.5, 12.9, 13.1, 20):  # the messages do not stop at the same moment
    for shift in (0, 3, 7):
      value = drive(tmp_path / 'shown.json', {a: gap + shift * (a == 0x411) for a, gap in every.items()}, seconds)
      assert {k: value[k] for k in known} == known and 9 <= value['stamp'] <= 10, (seconds, shift, value)


def test_one_message_that_goes_missing_is_not_known(tmp_path):
  value = drive(tmp_path / 'shown.json', {0x411: 20, 0x401: 20, 0x414: 10, 0x3A6: 10}, 20, quiet=(0x401,))
  assert value['mirrors'] is None and value['locked'] is True and value['stamp'] > 18.5  # written once a second
