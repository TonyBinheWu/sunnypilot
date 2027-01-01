import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.spas import checksum
from opendbc.car.hyundai.values import HyundaiSafetyFlags
from openpilot.selfdrive.car import park_steer as ps


class Sm(dict):
  pass


class Bench:
  """A standing EV6: the steering agrees 60 ms after it was asked and follows 0.1 s late, as andy741217 saw it"""
  def __init__(self, root, flag=True, car='KIA_EV6'):
    cp = NS(carFingerprint=car, passive=False, safetyConfigs=[NS(safetyParam=int(HyundaiSafetyFlags.CANFD_PARK_STEER) if flag else 0)])
    self.root = root
    self.steer = ps.ParkSteer(cp, root)
    self.steer.started, self.t, self.n = 0., 100., 0
    self.cs = NS(canValid=True, canTimeout=False, gearShifter='drive', standstill=True, vEgo=0., brakePressed=True, gasPressed=False,
                 seatbeltUnlatched=False, doorOpen=False)
    self.sm = Sm(carControl=NS(latActive=False, enabled=False), selfdriveState=NS(enabled=False))
    self.sm.valid = self.sm.alive = dict.fromkeys(self.sm, True)
    self.angle, self.torque, self.fault, self.state, self.lamp = 4., 0, False, 3, False
    self.agreed, self.asked, self.late, self.follows, self.answers, self.drop_at, self.quiet = 1, None, [], True, True, None, False
    self.sent = []

  def ask(self, action='start'):
    (self.root / 'request.json').write_text(json.dumps({'stamp': self.t, 'action': action}))

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def tick(self):
    self.t = round(self.t + .01, 3)
    self.n += 1
    wheel, mdps, stock = bytearray(16), bytearray(24), bytearray(24)
    wheel[3:5] = round(self.angle * 10).to_bytes(2, 'little', signed=True)
    mdps[5], mdps[6] = self.agreed << 1, 0x40 if self.fault else 0
    mdps[10:12] = (self.torque + 4095).to_bytes(2, 'little')
    stock[11] = self.state << 2
    if not self.quiet:
      self.steer.observe([(0, [(0x125, bytes(wheel), 0), (0xEA, bytes(mdps), 0), (0x165, bytes(stock), 0), (0x165, bytes(stock), 128)])], self.t)
    sends = self.steer.update(self.cs, self.sm, self.lamp, self.t)
    assert len(sends) <= 1
    state = angle = None
    if sends:
      data = sends[0].dat
      assert sends[0].address == 0x165 and sends[0].src == 0 and int.from_bytes(data[:2], 'little') == checksum(0x165, data)
      assert not any(data[2:11]) and not any(data[14:])
      state, angle = data[11] >> 2, int.from_bytes(data[12:14], 'little', signed=True) / 10
      self.sent.append((self.t, state, angle))
    if state == 4:
      self.asked = self.asked or self.t
      if self.answers and self.t - self.asked >= .05:
        self.agreed = 2
    elif state is None:
      self.asked, self.agreed = None, 1
    if self.drop_at is not None and self.t >= self.drop_at:
      self.agreed, self.asked, self.drop_at = 1, None, None
    self.late.append(angle if state == 5 else None)
    if self.follows and len(self.late) > 10 and self.late[-10] is not None and self.agreed == 2:
      self.angle = self.late[-10]

  def run(self, seconds):
    for _ in range(round(seconds * 100)):
      self.tick()

  def until_end(self, limit=20.):
    for _ in range(round(limit * 100)):
      self.tick()
      if self.steer.phase is None:
        return self.told()
    raise AssertionError('never ended')


@pytest.fixture
def bench(tmp_path):
  return Bench(tmp_path)


@pytest.mark.parametrize('gear', ['drive', 'reverse'])
def test_the_wheel_turns_to_both_sides_and_back(bench, gear):
  bench.cs.gearShifter = gear
  bench.run(.5)
  assert not bench.sent  # nothing by itself
  bench.ask()
  result = bench.until_end()
  assert result['reason'] == 'done' and not result['running'] and result['gear'] == gear
  assert result['left'] == pytest.approx(20, abs=.5) and result['right'] == pytest.approx(20, abs=.5) and result['drops'] == 0
  assert bench.angle == pytest.approx(4., abs=.5)
  steps = [(b[2] - a[2]) / (b[0] - a[0]) for a, b in zip(bench.sent, bench.sent[1:], strict=False) if a[1] == b[1] == 5]
  assert max(map(abs, steps)) < 31  # 20 degrees a second, in steps of 0.1
  assert all(-16.1 <= angle <= 24.1 for _, _, angle in bench.sent)
  count = len(bench.sent)
  bench.run(2)
  assert len(bench.sent) == count  # once


@pytest.mark.parametrize('change,reason', [
  (lambda b: setattr(b.cs, 'brakePressed', False), 'brake'), (lambda b: setattr(b.cs, 'gasPressed', True), 'gas'),
  (lambda b: setattr(b.cs, 'standstill', False), 'moving'),
  (lambda b: setattr(b.cs, 'vEgo', .1), 'moving'), (lambda b: setattr(b.cs, 'gearShifter', 'park'), 'gear'),
  (lambda b: setattr(b.cs, 'gearShifter', 'reverse'), 'gear'),
  (lambda b: setattr(b.cs, 'seatbeltUnlatched', True), 'belt'), (lambda b: setattr(b.cs, 'doorOpen', True), 'door'),
  (lambda b: setattr(b.cs, 'canValid', False), 'can'),
  (lambda b: setattr(b.sm['carControl'], 'latActive', True), 'openpilot'), (lambda b: setattr(b.sm['selfdriveState'], 'enabled', True), 'openpilot'),
  (lambda b: b.sm.valid.update(carControl=False), 'openpilot'), (lambda b: setattr(b, 'lamp', True), 'lamp'), (lambda b: setattr(b, 'state', 5), 'parking'),
  (lambda b: setattr(b, 'fault', True), 'fault'), (lambda b: setattr(b, 'torque', -360), 'hands'), (lambda b: setattr(b, 'quiet', True), 'silent'),
  (lambda b: b.ask('stop'), 'stopped')])
def test_what_ends_it(bench, change, reason):
  bench.run(.1)
  bench.ask()
  bench.run(1.)
  assert bench.sent[-1][1] == 5
  change(bench)
  bench.run(.35)
  count = len(bench.sent)
  bench.run(1.)
  assert len(bench.sent) == count and bench.told()['reason'] == reason


def test_what_keeps_it_from_starting(bench):
  bench.cs.brakePressed = False
  bench.run(.1)
  bench.ask()
  bench.run(.2)
  assert not bench.sent and bench.told()['reason'] == 'brake'
  bench.cs.brakePressed, bench.angle = True, 310.
  bench.run(.1)
  bench.ask()
  bench.run(.2)
  assert not bench.sent and bench.told()['reason'] == 'turned'


def test_a_short_push_at_the_wheel_is_no_grip(bench):
  bench.run(.1)
  bench.ask()
  bench.run(1.)
  bench.torque = 400
  bench.run(.15)
  bench.torque = 0
  assert bench.until_end()['reason'] == 'done'


def test_it_asks_again_when_the_steering_lets_go(bench):
  bench.run(.1)
  bench.ask()
  bench.drop_at = bench.t + 1.5
  result = bench.until_end()
  assert result['reason'] == 'done' and result['drops'] == 1


def test_it_gives_up(bench):
  bench.answers = False
  bench.run(.1)
  bench.ask()
  assert bench.until_end()['reason'] == 'no_answer'
  bench.answers, bench.follows = True, False
  bench.ask()
  bench.run(.2)
  assert bench.until_end()['reason'] == 'not_following'


def test_an_error_never_reaches_the_control_loop(bench):
  bench.run(.1)
  bench.ask()
  bench.run(1.)
  count = len(bench.sent)
  del bench.cs.brakePressed
  bench.run(1.)
  assert len(bench.sent) == count and not bench.steer.enabled


def test_old_requests_and_other_cars_are_ignored(tmp_path):
  bench = Bench(tmp_path)
  bench.ask()
  bench.t += 1.
  bench.run(1.)
  assert not bench.sent
  for kw in ({'flag': False}, {'car': 'HYUNDAI_IONIQ_5'}):
    other = Bench(tmp_path, **kw)
    other.ask()
    other.run(1.)
    assert not other.sent and not other.steer.enabled


@pytest.mark.parametrize('gear', [5, 7])
def test_together_with_the_panda(tmp_path, gear):
  panda = pytest.importorskip('opendbc.safety.tests.test_hyundai_park_steer')
  car, bench = panda.Car(), Bench(tmp_path)
  car.gear, car.angle, bench.cs.gearShifter = gear, 4., 'drive' if gear == 5 else 'reverse'
  bench.run(.1)
  bench.ask()
  out, blocked = [], 0
  while True:
    count = len(bench.sent)
    for _ in range(2):  # the host runs at 100 Hz, the parking ECU sends at 50
      bench.tick()
    if len(bench.sent) > count:
      _, state, angle = bench.sent[-1]
      blocked += not car.ask(0x165, panda.wish(state, angle))
    sent = car.cycle()[0]
    if sent is not None:
      out.append(panda.told(sent))
    car.angle = bench.angle
    if bench.steer.phase is None:
      break
  assert bench.told()['reason'] == 'done' and blocked == 0
  assert max(a for s, a in out if s == 5) == pytest.approx(24., abs=.2) and min(a for s, a in out if s == 5) == pytest.approx(-16., abs=.2)
  assert [car.cycle()[0] for _ in range(5)][2:] == [None] * 3
