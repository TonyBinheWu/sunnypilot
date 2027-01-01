"""A held button moves the EV6 from P to P: this side, the real Panda code and a simple car together."""
import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.values import HyundaiSafetyFlags
from opendbc.safety.tests.test_hyundai_park_move import D, N, P, R, Car as PandaCar
from openpilot.selfdrive.car import park_move as pm

GEARS = {P: 'park', R: 'reverse', N: 'neutral', D: 'drive'}


class Bench:
  """20 ms at a time. The phone says every 50 ms what it holds"""
  def __init__(self, root, flag=True, on=True, way=None, press=0, found=1, **car):
    cp = NS(carFingerprint='KIA_EV6', passive=False, safetyConfigs=[NS(safetyParam=int(HyundaiSafetyFlags.CANFD_PARK_STEER) if flag else 0)])
    self.car, self.root, self.link = PandaCar(**car), root, pm.ParkLink(root)
    self.car.ahead = found or 1
    self.on, self.found = on, found
    self.move = pm.ParkMove(cp, NS(get_bool=lambda _: self.on, get_int=lambda _: self.found), root)
    self.t, self.way, self.press, self.phone, self.host = 1000., way, press, True, True
    self.cs = NS(canValid=True, canTimeout=False, gearShifter='park', standstill=True, vEgo=0., gasPressed=False, brakePressed=False, seatbeltUnlatched=False,
                 doorOpen=False, cruiseState=NS(enabled=False))
    self.sm = type('Sm', (dict,), {})(carControl=NS(latActive=False, enabled=False), selfdriveState=NS(enabled=False))
    self.sm.valid = self.sm.alive = dict.fromkeys(self.sm, True)
    self.lamp, self.deaf, self.refused, self.stock = False, set(), 0, 3
    self.run(.3)

  def hold(self, way):
    self.press, self.way = self.press + 1, way
    return self

  def release(self):
    self.way = None

  def frames(self):
    yes, car = self.car.agreed, self.car
    answer = {a: bytearray(size) for a, size in ((0xEA, 24), (0x175, 24), (0xF5, 32), (0x60, 32), (0x2B5, 32), (0x165, 24), (0x16A, 32))}
    answer[0xEA][5], answer[0xEA][10:12] = (2 if yes and 'steering' not in self.deaf else 1) << 1, (car.torque + 4095).to_bytes(2, 'little')
    answer[0x175][17], answer[0x175][9] = 4 if yes else 2, 16 if yes else 0
    answer[0xF5][24], answer[0x60][7], answer[0x2B5][5] = 4 if yes and car.listens else 2, int(yes), 64 if yes and '2b5' not in self.deaf else 0
    answer[0x165][11], answer[0x16A][15] = self.stock << 2, self.stock
    ours = car.log[-1][3] if car.log else None
    return [(0, [(a, bytes(d), 0) for a, d in answer.items()] + ([(0x16A, ours, 128)] if ours else []))]

  def tick(self):
    car = self.car
    self.t += .02
    if self.phone and round(self.t * 50) % 3 == 0:
      self.link.tell(self.t, self.press, self.way is not None, self.way or 'forward')
    car.brake, car.gas = self.cs.brakePressed, 20 if self.cs.gasPressed else 0
    self.cs.gearShifter, self.cs.vEgo, self.cs.standstill = GEARS[car.gear], car.speed / 3.6, car.speed < .1
    if self.host:
      self.move.observe(self.frames(), self.t)
      for message in self.move.update(self.cs, self.sm, self.lamp, self.t):
        self.refused += not car.ask(message.address, message.dat)
    car.cycle()

  def run(self, seconds):
    for _ in range(round(seconds * 50)):
      self.tick()
    return self

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def parked(self, within=8.):
    """Without anything from here it stands soon and ends in P"""
    before = self.car.went
    self.run(within)
    assert self.car.gear == P and self.car.speed == 0 and self.car.went - before < .45 and self.move.phase is None
    return True


@pytest.fixture
def bench(tmp_path):
  return Bench(tmp_path)


@pytest.mark.parametrize('way,gear', [('forward', D), ('back', R)])
def test_it_moves_while_held_and_ends_in_p(bench, way, gear):
  bench.run(1)
  assert bench.told() | {'stamp': 0} == {'stamp': 0, 'park': True, 'session': False, 'ready': True, 'moving': False, 'moved': 0., 'speed': 0., 'shift': False,
                                         'phase': None,
                                         'gear': 'park', 'reason': None, 'missing': []}
  bench.hold(way).run(6)
  assert bench.car.gear == gear and .5 < bench.car.speed <= 1 and bench.told()['moving'] and bench.told()['moved'] == pytest.approx(bench.car.went, abs=.15)
  assert not bench.refused
  bench.release()
  bench.run(2.5)
  assert bench.car.speed == 0 and bench.car.gear == gear and bench.told()['phase'] == 'rest' and bench.told()['reason'] == 'released' and bench.told()['ready']
  other = {'forward': 'back', 'back': 'forward'}[way]
  before = bench.car.went
  bench.hold(other).run(6)
  assert bench.car.gear == {D: R, R: D}[gear] and bench.car.went > before + .3
  bench.release()
  assert bench.parked(16)
  count = len(bench.car.log)
  bench.run(2)
  assert all(drive is None for *_, drive in bench.car.log[count:])
  bench.hold(way).run(6)
  assert bench.car.speed > .5


@pytest.mark.parametrize('lost', ['phone', 'host'])
def test_a_lost_phone_or_a_dead_process(bench, lost):
  bench.hold('back').run(6)
  before = bench.car.went
  setattr(bench, lost, False)
  bench.run(2.6)
  assert bench.car.speed == 0 and bench.car.went - before < .5
  bench.run(8)
  assert bench.car.gear == P and bench.car.cycle() == (None, None)


ENDS = [('gasPressed', True, 'gas'), ('doorOpen', True, 'door'), ('seatbeltUnlatched', True, 'belt'), ('canValid', False, 'can')]


@pytest.mark.parametrize('name,value,reason', ENDS)
def test_what_ends_it_and_keeps_it_from_beginning(bench, tmp_path, name, value, reason):
  bench.hold('back').run(5)
  setattr(bench.cs, name, value)
  bench.run(.2)
  assert bench.told()['reason'] == reason and bench.told()['phase'] == 'end'
  assert bench.parked()
  assert bench.told()['reason'] == reason and not bench.told()['ready']
  bench.hold('back').run(2)
  assert bench.car.gear == P and bench.move.phase is None
  setattr(bench.cs, name, not value)
  bench.run(4)
  assert bench.move.phase is None  # the press from before is used up
  bench.release()
  bench.run(.2)
  bench.hold('back').run(5)
  assert bench.car.speed > .5


def test_openpilot_hands_or_the_cars_own_parking_end_it(bench):
  bench.hold('back').run(5)
  bench.sm['selfdriveState'].enabled = True
  bench.run(.2)
  assert bench.told()['reason'] == 'openpilot' and bench.parked()
  bench.sm['selfdriveState'].enabled = False
  bench.release()
  bench.run(1)
  bench.hold('forward').run(5)
  bench.car.torque = 600
  bench.run(.2)
  assert bench.told()['reason'] == 'hands'
  bench.car.torque = 0
  assert bench.parked()
  bench.release()
  bench.run(1)
  bench.hold('forward').run(5)
  bench.stock = 5
  bench.run(.2)
  assert bench.told()['reason'] == 'parking'


def test_the_brake_stops_it_and_it_takes_a_new_press(bench):
  bench.hold('back').run(5)
  bench.cs.brakePressed = True
  bench.run(1)
  assert bench.car.speed == 0 and bench.told()['reason'] == 'brake' and bench.told()['phase'] == 'rest'
  bench.cs.brakePressed = False
  bench.run(1)
  assert bench.car.speed == 0
  bench.release()
  bench.run(.2)
  bench.hold('back').run(4)
  assert bench.car.speed > .5


@pytest.mark.parametrize('name', ['steering', '2b5'])
def test_every_answer_is_needed_before_a_gear(bench, name):
  bench.deaf.add(name)
  bench.hold('back').run(1.5)
  assert bench.told()['reason'] == 'no_answer' and bench.told()['missing'] == [name]
  assert all(drive is None or drive[16] & 7 == 0 for *_, drive in bench.car.log)
  assert bench.parked()


def test_a_car_that_does_not_shift_or_does_not_move(tmp_path):
  bench = Bench(tmp_path, no_shift=True)
  bench.hold('back').run(6)
  assert bench.told()['reason'] == 'no_gear' and bench.parked()
  (tmp_path / 'b').mkdir()
  bench = Bench(tmp_path / 'b')
  cycle = bench.car.cycle

  def stuck():
    sent = cycle()
    bench.car.speed = 0.
    return sent
  bench.car.cycle = stuck
  bench.hold('back').run(10)
  assert bench.told()['reason'] == 'no_move'
  bench.run(8)
  assert bench.car.gear == P and bench.move.phase is None


def test_the_drive_that_stops_listening_is_told_at_once_and_p_follows(bench):
  bench.hold('forward').run(6)
  bench.car.listens = False
  bench.run(.4)
  assert bench.told()['reason'] == 'let_go' and bench.told()['phase'] == 'end'
  assert bench.parked()


def test_the_driver_is_told_to_shift_when_p_does_not_go_in(bench):
  bench.hold('forward').run(6)
  bench.car.no_shift = True
  bench.release()
  bench.run(2)
  assert not bench.told()['shift']
  bench.run(16)
  assert bench.told()['shift'] and bench.car.speed == 0
  bench.car.gear = P
  bench.run(4)
  assert bench.move.phase is None and not json.loads((bench.root / 'state.json').read_text())['shift']


def test_right_after_the_end_it_waits_for_the_panda(bench):
  bench.hold('back').run(5)
  bench.phone = False
  bench.run(1)
  while bench.move.phase is not None:
    bench.tick()
  bench.phone = True
  bench.hold('back').run(.5)
  assert bench.told()['reason'] == 'busy' and bench.move.phase is None
  bench.release()
  bench.run(3.5)
  bench.hold('back').run(6)
  assert bench.car.speed > .5 and bench.told()['reason'] is None


def test_nothing_moves_before_the_test_in_p_found_a_way(tmp_path):
  bench = Bench(tmp_path, found=0)
  bench.run(1)
  assert bench.told()['reason'] == 'untested' and not bench.told()['ready']
  bench.hold('back').run(2)
  assert bench.car.gear == P and bench.car.log[-1][3] is None
  (tmp_path / 'b').mkdir()
  bench = Bench(tmp_path / 'b', found=8)
  bench.hold('back').run(6)
  assert bench.car.speed > .5


def test_ten_metres_of_one_press(bench):
  bench.hold('back').run(60)
  assert bench.told()['reason'] == 'limit' and 9.9 < bench.car.went < 10.5 and bench.car.speed == 0
  assert bench.car.gear == P  # held for 10 s more, nobody lets go and presses again


@pytest.mark.parametrize('change,reason', [(lambda b: setattr(b.car, 'gear', D), 'not_park'), (lambda b: setattr(b.cs, 'brakePressed', True), 'brake'),
                                           (lambda b: setattr(b, 'lamp', True), 'lamp'), (lambda b: setattr(b.car, 'torque', 400), 'hands')])
def test_where_it_does_not_begin(bench, change, reason):
  bench.run(.5)
  change(bench)
  for _ in range(10):
    bench.car.speed = 0.
    bench.tick()
  assert bench.told()['reason'] == reason and not bench.told()['ready']
  bench.hold('back')
  for _ in range(20):
    bench.car.speed = 0.
    bench.tick()
  assert bench.move.phase is None and bench.car.log[-1][3] is None


def test_a_button_that_was_held_before_it_listened_does_nothing(tmp_path):
  bench = Bench(tmp_path, way='back', press=7).run(2)
  assert bench.move.phase is None


@pytest.mark.parametrize('kw', [{'flag': False}, {'on': False}])
def test_nothing_without_the_switch(tmp_path, kw):
  bench = Bench(tmp_path, **kw)
  bench.hold('back').run(2)
  assert bench.car.gear == P and not (tmp_path / 'state.json').exists()


def test_the_switch_works_without_another_start_but_not_for_a_held_button(tmp_path):
  bench = Bench(tmp_path, on=False)
  bench.hold('back').run(1)
  bench.on = True
  bench.run(3)
  assert bench.car.gear == P and bench.told()['ready']
  bench.release()
  bench.run(.2)
  bench.hold('back').run(5)
  assert bench.car.speed > .5
  bench.on = False
  bench.run(1)
  assert bench.car.speed > .5  # not in the middle of a move
  bench.release()
  assert bench.parked(16)
  bench.hold('back').run(2)
  assert bench.car.gear == P


def test_an_error_ends_it_in_p(bench):
  bench.hold('back').run(5)
  del bench.cs.seatbeltUnlatched
  bench.run(.1)
  assert not bench.move.enabled
  bench.run(8)
  assert bench.car.gear == P and bench.car.speed == 0
