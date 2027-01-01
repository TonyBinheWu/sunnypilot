"""The test in P that looks for a way the car listens to without a break: this side, the real Panda code and a simple car together."""
import json
from types import SimpleNamespace as NS

import pytest

from opendbc.car.hyundai.values import HyundaiSafetyFlags
from opendbc.safety.tests.test_hyundai_park_hold import Car as PandaCar
from openpilot.selfdrive.car import park_probe as pp


class Bench:
  """works: the distances at which this car leaves out the stock messages. quiet: what its parking computer says when it is asked to be quiet"""
  def __init__(self, root, works=(8,), quiet='quiet'):
    cp = NS(carFingerprint='KIA_EV6', passive=False, safetyConfigs=[NS(safetyParam=int(HyundaiSafetyFlags.CANFD_PARK_STEER))])
    self.car, self.root, self.works, self.mode, self.stored = PandaCar(), root, works, quiet, {}
    self.probe = pp.ParkProbe(cp, NS(put_int_nonblocking=self.stored.__setitem__), root)
    self.probe.started, self.t = 0., 100.
    self.cs = NS(canValid=True, canTimeout=False, gearShifter='park', standstill=True, vEgo=0., gasPressed=False, seatbeltUnlatched=False, doorOpen=False)
    self.sm = type('Sm', (dict,), {})(carControl=NS(latActive=False, enabled=False), selfdriveState=NS(enabled=False))
    self.sm.valid = self.sm.alive = dict.fromkeys(self.sm, True)
    self.since, self.muted, self.session, self.replies, self.asked, self.states, self.stuck = None, False, 0., [], [], [], False

  def press(self, action='start'):
    (self.root / 'request.json').write_text(json.dumps({'stamp': self.t, 'action': action}))

  def told(self):
    return json.loads((self.root / 'state.json').read_text())

  def tick(self):
    self.t = round(self.t + .02, 3)
    drive = None
    if not self.muted:
      _, drive = self.car.cycle()
    else:
      self.car.advance(20000)
      self.car.n = (self.car.n + 1) % 256
      self.car.body()
      if self.t - self.session > 5 and not self.stuck:
        self.muted = False  # by itself
    if drive:
      assert drive[16] == 0 and drive[19] == 0 and drive[21] == 0  # no gear, no speed, no pedal
    self.since = (self.since or self.t) if drive else None
    held = self.since is not None and self.t - self.since > .1
    # Somebody looks between the two messages every 0.6 s, and takes the stock one where its counter still follows
    if held and (drive[2] - self.car.n) % 256 not in self.works and round((self.t - self.since) * 50) % 30 == 0:
      held = False
    frames = {0xEA: bytearray(24), 0x175: bytearray(24), 0xF5: bytearray(32), 0x60: bytearray(32), 0x2B5: bytearray(32)}
    frames[0xEA][5], frames[0xEA][10:12] = (2 if held else 1) << 1, (4095).to_bytes(2, 'little')
    frames[0x175][17], frames[0x175][9] = 4 if held else 2, 16 if held else 0
    frames[0xF5][24], frames[0x60][7], frames[0x2B5][5] = 4 if held else 2, int(held), 64 if held else 0
    if not self.muted:
      frames[0x165], frames[0x16A] = bytearray(24), bytearray(32)
      frames[0x165][11], frames[0x16A][15] = 3 << 2, 3
    self.probe.observe([(0, [(a, bytes(d), 0) for a, d in frames.items()] + [(0x7B9, d, 0) for d in self.replies])], self.t)
    self.replies = []
    for address, data, _ in self.probe.update(self.cs, self.sm, False, self.t):
      allowed = self.car.ask(address, data)
      if address == 0x7B1:
        assert allowed
        self.asked.append(data[:3].hex())
        self.answer(data)
    self.states.append(self.probe.phase)

  def answer(self, data):
    if self.mode in ('no_answer', 'refused'):
      if self.mode == 'refused':
        self.replies = [bytes.fromhex('037f101200000000')]
      return
    self.replies = [{0x10: bytes.fromhex('065003001901f400') if data[2] == 3 else bytes.fromhex('0650010019000000'),
                     0x28: bytes.fromhex('0268030000000000') if data[2] == 3 else bytes.fromhex('0268000000000000')}[data[1]]]
    if data[1] == 0x28 and self.mode != 'goes_on':
      self.muted, self.session = data[2] == 3 or self.stuck, self.t

  def run(self, seconds):
    for _ in range(round(seconds * 50)):
      self.tick()
    return self

  def finish(self):
    for _ in range(50 * 90):
      self.tick()
      if self.probe.phase is None:
        return self.told()
    raise AssertionError('it does not end')


def test_it_finds_the_distance_that_works_and_keeps_it(tmp_path):
  bench = Bench(tmp_path).run(.5)
  assert not bench.stored
  bench.press()
  told = bench.finish()
  assert told['reason'] == 'done' and told['ahead'] == 8 and bench.stored == {'PhoneParkAhead': 8} and told['quiet'] == 'quiet'
  assert [t['clean'] for t in told['tries']] == [False, False, True, False] and min(told['tries'][0]['breaks'].values()) > 8
  assert bench.asked == ['021003', '032803', '032800', '021001'] and not bench.muted
  assert bench.t - 100 < 50


def test_a_car_where_nothing_works_stays_locked(tmp_path):
  bench = Bench(tmp_path, works=(), quiet='no_answer')
  bench.run(.1)
  bench.press()
  told = bench.finish()
  assert told['reason'] == 'breaks' and told['ahead'] == 0 and bench.stored == {'PhoneParkAhead': 0} and told['quiet'] == 'no_answer'


@pytest.mark.parametrize('mode', ['refused', 'goes_on', 'no_answer'])
def test_what_the_parking_computer_says(tmp_path, mode):
  bench = Bench(tmp_path, works=(1, 2, 8, 128), quiet=mode)
  bench.run(.1)
  bench.press()
  told = bench.finish()
  assert told['quiet'] == mode and told['reason'] == 'done' and told['ahead'] == 1


def test_a_parking_computer_that_does_not_come_back_is_told(tmp_path):
  bench = Bench(tmp_path)
  bench.stuck = True
  bench.run(.1)
  bench.press()
  assert bench.finish()['reason'] == 'stays' and bench.stored == {'PhoneParkAhead': 0}


@pytest.mark.parametrize('name,value,reason', [('doorOpen', True, 'door'), ('gasPressed', True, 'gas'), ('gearShifter', 'drive', 'not_park'), ('seatbeltUnlatched', True, 'belt')])
def test_it_ends_when_something_is_not_right(tmp_path, name, value, reason):
  bench = Bench(tmp_path).run(.1)
  bench.press()
  bench.run(12)
  setattr(bench.cs, name, value)
  assert bench.finish()['reason'] == reason and bench.stored == {'PhoneParkAhead': 0}


def test_stopped_by_the_driver(tmp_path):
  bench = Bench(tmp_path).run(.1)
  bench.press()
  bench.run(3)
  bench.press('stop')
  assert bench.finish()['reason'] == 'stopped'
