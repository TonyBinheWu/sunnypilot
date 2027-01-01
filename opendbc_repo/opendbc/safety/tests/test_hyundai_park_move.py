"""Moving the EV6 by its parking ECU's messages: what the Panda sends, how it stops, and that it ends in P by itself."""
import pytest

from opendbc.car.hyundai.spas import checksum
from opendbc.car.hyundai.values import HyundaiSafetyFlags as Flag
from opendbc.safety.tests.test_hyundai_park_hold import ACTIVE, ASK, DRIVE, Car as HoldCar, wish as hold_wish
from opendbc.safety.tests.test_hyundai_park_steer import PARK, STOCK, sealed, told, wish as steer_wish

BACK, AHEAD = 2, 4
P, R, N, D = 0, 7, 6, 5
SHIFTS = {1: P, 2: R, 3: N, 4: D}


def wish(state, way, go=0, **other):
  data = bytearray(32)
  data[15], data[16], data[19] = state, way, go
  for at, value in other.items():
    data[int(at[1:])] = value
  return sealed(0x16A, data)


class Car(HoldCar):
  """It does what the recorded one did: agrees after 0.05 s, shifts after 0.1 s, moves off about 2 s after 'go' and stops within 2 s. And it creeps
  away in D and R as soon as nobody holds it. Its parking brake is on in P and only goes when it is asked to. With it on in a gear for 0.7 s the drive
  ECU stops listening, also for another gear, until it is asked anew. That happened at the first try in the car."""
  def __init__(self, flags=PARK, deaf=False, no_shift=False):
    self.ahead = 1
    self.epb, self.listens, self.stuck, self.off_for, self.on_for, self.epb_broken = True, True, 0, 0, 0, False
    self.agreed, self.brake, self.gas, self.deaf, self.no_shift = False, False, 0, deaf, no_shift
    self.controlled = self.shift_at = self.asked_for = 0
    self.log, self.went = [], 0.
    super().__init__(flags)
    self.speed = self.went = 0.  # it was in D until now
    self.log.clear()
    super().cycle()

  def body(self):
    super().body()
    brake, gear = bytearray(24), bytearray(32)
    brake[2] = gear[2] = self.n
    brake[17], brake[10] = 4 if self.agreed else 2, (2 if self.brake else 0) | (0x40 if self.epb else 0)
    self.rx(0x175, sealed(0x175, brake))
    drive = bytearray(32)
    drive[2], drive[24] = self.n, 4 if self.agreed and self.listens else 2
    self.rx(0xF5, sealed(0xF5, drive))
    gear[24], gear[5] = self.gear, self.gas
    self.rx(0x35, sealed(0x35, gear))

  def cycle(self, **kw):
    steer, drive = super().cycle(**kw)
    self.controlled = self.controlled + 1 if drive else 0
    self.agreed = self.controlled > 2 and not self.deaf
    speed, go, asks = 0., False, 0
    if drive:
      assert int.from_bytes(drive[:2], 'little') == checksum(0x16A, drive) and drive[2] == (self.n + self.ahead) % 256
      assert drive[3:15] == DRIVE[3:15] and drive[22:] == DRIVE[22:] and drive[17] == DRIVE[17] and drive[20] == DRIVE[20]
      speed, go, asks = drive[19] / 100, drive[18] & 7 == 0 and drive[19] > 0, drive[16] & 7
      if drive[15] & 7 == ASK:
        self.listens, self.stuck = True, 0
      self.off_for = self.off_for + 1 if drive[16] & 8 else 0
      self.on_for = self.on_for + 1 if drive[16] & 16 else 0
      assert not go or not self.epb  # never against the parking brake
      assert not (drive[16] & 8 and go) and not (drive[16] & 16 and self.gear != P)
      assert speed in (0., 1.) and drive[21] <= 100
      assert not asks or self.speed <= 5 / 32 and not go  # never shifts while it rolls
    self.epb = (self.epb and self.off_for < 4 or self.on_for > 10) or self.epb_broken
    self.stuck = self.stuck + 1 if self.epb and self.gear in (D, R) else 0
    self.listens = self.listens and self.stuck < 35
    asks = asks if self.listens else 0
    self.shift_at = self.shift_at + 1 if asks and asks == self.asked_for else int(bool(asks))
    self.asked_for = asks
    if asks and self.shift_at == 5 and not self.no_shift:
      self.gear = SHIFTS[asks]
    if self.brake:
      self.speed = max(self.speed - .1, 0.)
    elif go and self.agreed and self.listens and not self.epb and self.gear in (D, R) and drive[21] >= 90:
      self.speed = min(self.speed + .02, speed * .85)
    elif drive:
      self.speed = max(self.speed - .02, 0.)
    elif self.gear in (D, R):
      self.speed = min(self.speed + .05, 6.)
    self.went += self.speed / 3.6 * .02
    self.log.append((self.gear, self.speed, steer, drive))
    return steer, drive

  def move(self, state, way, go=0, **other):
    return self.ask(0x16A, wish(state, way, go, **other)), self.cycle()

  def begin(self, way=BACK):
    for _ in range(8):
      allowed, (steer, drive) = self.move(ASK, way)
      assert allowed and steer and drive
    for _ in range(20):
      self.move(ACTIVE, way)
    assert self.gear == P and self.agreed  # not before it says go
    for _ in range(20):
      self.move(ACTIVE, way, 1)
    assert self.gear == {BACK: R, AHEAD: D}[way] and self.speed == 0
    return self

  def run(self, way=BACK, seconds=5.):
    for _ in range(round(seconds * 50)):
      assert self.move(ACTIVE, way, 1)[0]
    return self

  def silent(self, seconds):
    return [self.cycle() for _ in range(round(seconds * 50))]

  def parked(self):
    """It stands in P with the parking brake on, and our messages have ended"""
    return self.gear == P and self.epb and self.speed == 0 and self.cycle() == (None, None)


@pytest.mark.parametrize('way,gear', [(BACK, R), (AHEAD, D)])
def test_the_whole_way_from_p_to_p(way, gear):
  car = Car().begin(way).run(way, 6)
  assert .5 < car.speed < 1 and car.went > .5
  built = [drive[21] for _, _, _, drive in car.log if drive]
  assert max(b - a for a, b in zip(built, built[1:], strict=False)) == 2 and max(built) == 100
  for _, _, steer, _ in car.log[3:]:
    if steer:
      assert told(steer)[1] == 1.3 and steer[14:] == STOCK[14:]
  before = car.went
  car.silent(.1)  # the host is gone: the Panda does the rest
  assert [d[19] for _, d in [car.cycle()]] == [0]
  car.silent(8)
  assert car.parked() and car.went - before < .4


def test_let_go_it_stops_and_goes_on_in_the_other_direction():
  car = Car().begin().run()
  for _ in range(100):
    steer, drive = car.move(ACTIVE, BACK)[1]
    assert steer and drive[19] == 0 and drive[18] & 7 == 5
  assert car.speed == 0 and car.gear == R
  seen = []
  for _ in range(200):
    car.move(ACTIVE, AHEAD, 1)
    seen.append(car.gear)
  assert [g for i, g in enumerate(seen) if not i or seen[i - 1] != g] == [R, N, D] and car.speed > .5


def test_a_change_of_direction_while_it_rolls_stops_first():
  car = Car().begin().run()
  steer, drive = car.move(ACTIVE, AHEAD, 1)[1]
  assert drive[19] == 0 and drive[16] & 7 == 0 and car.speed > .5


ENDS = [('gas', 20), ('torque', 600), ('torque', -400), ('doors', '2712100000000000'), ('doors', '2712100100040000'), ('speed', 3.), ('angle', 50.)]


@pytest.mark.parametrize('name,value', ENDS)
def test_whatever_is_wrong_stops_it_and_it_ends_in_p(name, value):
  car = Car().begin().run()
  setattr(car, name, value)
  for _ in range(40):
    car.move(ACTIVE, BACK, 1)
  assert car.log[-1][3][19] == 0
  if name not in ('speed', 'angle'):
    setattr(car, name, {'gas': 0, 'torque': 0, 'doors': '2712100000040000'}[name])
  for _ in range(40):
    assert not car.ask(0x16A, wish(ACTIVE, BACK, 1))  # it does not go on, also when all is well again
    car.cycle()
  before = car.went
  car.silent(10)
  assert car.parked() and car.went - before < .4


def test_openpilot_in_control_stops_it():
  car = Car().begin().run()
  car.s.set_controls_allowed(True)
  car.move(ACTIVE, BACK, 1)
  assert car.move(ACTIVE, BACK, 1)[1][1][19] == 0
  car.silent(8)
  assert car.parked()


@pytest.mark.parametrize('address', [0x35, 0xA0, 0x125, 0xEA, 0x175, 0x411])
def test_without_what_it_has_to_know_it_stops(address):
  car = Car().begin().run()
  car.mute.add(address)
  sent = [car.move(ACTIVE, BACK, 1)[1][1] for _ in range(40)]
  assert sent[-1][19] == 0 and sent[-1][18] & 7 == 5
  car.mute.clear()
  car.silent(8)
  assert car.parked()


def test_the_brake_pauses_it():
  car = Car().begin().run()
  car.brake = True
  car.move(ACTIVE, BACK, 1)
  assert car.move(ACTIVE, BACK, 1)[1][1][19] == 0
  car.brake = False
  car.run(BACK, 4)
  assert car.speed > .5


def test_a_car_that_does_not_agree_is_never_shifted():
  car = Car(deaf=True)
  for _ in range(8):
    car.move(ASK, BACK)
  for _ in range(100):
    car.move(ACTIVE, BACK, 1)
  assert all(d is None or d[16] & 7 == 0 and d[19] == 0 for *_, d in car.log) and car.gear == P
  car.silent(2)
  assert car.parked()


def test_if_p_does_not_go_in_it_holds_the_car_until_a_foot_is_on_a_pedal():
  car = Car().begin().run()
  car.no_shift = True
  car.silent(30)
  assert car.speed == 0 and car.cycle()[1][19] == 0 and car.gear == R
  car.brake = True
  car.silent(.1)
  assert car.cycle() == (None, None)


def test_one_go_lasts_a_minute_at_most():
  car = Car().begin()
  for _ in range(63 * 50):
    car.move(ACTIVE, BACK, 1)
  assert car.log[-1][3][19] == 0
  car.silent(8)
  assert car.parked()


@pytest.mark.parametrize('name,value', [('gear', D), ('gear', R), ('gear', N), ('speed', .04), ('torque', 600), ('gas', 5), ('brake', True),
                                        ('state', 4), ('state', 5), ('doors', '2712100000000000')])
def test_where_it_does_not_begin(name, value):
  car = Car()
  setattr(car, name, value)
  car.silent(.3)
  for _ in range(5):
    assert car.move(ASK, BACK)[1] == (None, None)
    car.speed = .04 if name == 'speed' else 0.


def test_it_begins_with_asking_and_pauses_after_the_end():
  car = Car()
  assert car.move(ACTIVE, BACK, 1)[1] == (None, None)
  car.begin()
  car.silent(2)
  assert car.parked()
  for _ in range(25):
    assert car.move(ASK, BACK)[1] == (None, None)
  car.silent(3)
  car.begin(AHEAD)


@pytest.mark.parametrize('byte', [b for b in range(2, 32) if b not in (15, 16, 17, 19)])
@pytest.mark.parametrize('value', [1, 5, 0xFF])
def test_the_host_cannot_name_a_speed_or_anything_else(byte, value):
  car = Car().begin().run(seconds=1)
  assert not car.ask(0x16A, wish(ACTIVE, BACK, 1, **{f'b{byte}': value}))


@pytest.mark.parametrize('state,way,go', [(ACTIVE, 1, 0), (ACTIVE, 3, 0), (ACTIVE, 0x62, 1), (ACTIVE, BACK, 2), (ACTIVE, BACK, 100), (3, BACK, 1),
                                          (6, BACK, 1)])
def test_no_other_gear_state_or_speed(state, way, go):
  car = Car().begin()
  assert not car.ask(0x16A, wish(state, way, go))


@pytest.mark.parametrize('byte,value', [(15, 0x14), (15, 0x15), (16, 2), (19, 100), (21, 2)])
def test_the_cars_own_parking_wins(byte, value):
  car = Car().begin()
  car.drive[byte] = value
  assert car.move(ACTIVE, BACK, 1)[1][1] is None


def test_the_hazard_lamps_do_not_end_it():
  car = Car().begin().run(seconds=4)
  car.drive[16] = 0x80
  sent = car.move(ACTIVE, BACK, 1)[1][1]
  assert sent[16] == 0x80 and sent[19] == 100


def test_a_damaged_stock_frame_is_left_out_and_it_goes_on():
  from opendbc.safety.tests.libsafety import libsafety_py
  car = Car().begin().run(seconds=4)
  broken = bytearray(sealed(0x16A, DRIVE))
  broken[30] ^= 1
  packet, out = libsafety_py.make_CANPacket(0x16A, 0, bytes(broken)), libsafety_py.make_CANPacket(0, 0, bytes(8))
  car.ask(0x16A, wish(ACTIVE, BACK, 1))
  assert not car.s.hyundai_spas_piggyback_release(packet, out)
  assert car.move(ACTIVE, BACK, 1)[1][1][19] == 100


def test_nothing_without_the_switch_and_nothing_beside_it():
  car = Car(PARK & ~int(Flag.CANFD_PARK_STEER))
  assert not car.move(ASK, BACK)[0] and car.cycle() == (None, None)
  car = Car().begin()
  assert not car.ask(0x16A, hold_wish(ACTIVE)) and not car.ask(0x165, steer_wish(ASK, 1.3)) and car.lamp() == (False, False)


@pytest.mark.parametrize('way', [BACK, AHEAD])
def test_the_parking_brake_goes_before_it_moves_and_comes_back_in_p(way):
  car = Car()
  assert car.epb
  car.begin(way).run(way, 6)
  drives = [drive for *_, drive in car.log if drive]
  asked = [i for i, d in enumerate(drives) if d[16] & 8]
  went = next(i for i, d in enumerate(drives) if d[19])
  assert 60 <= len(asked) <= 75 and asked[-1] - asked[0] == len(asked) - 1 and went > asked[-1] and not car.epb and car.speed > .5
  car.silent(8)
  assert car.parked() and any(d[16] & 0x17 == 0x11 for *_, d in car.log if d)


def test_a_parking_brake_that_stays_on_never_gets_a_go():
  car = Car()
  car.epb_broken = True
  car.begin(AHEAD)
  for _ in range(200):
    car.move(ACTIVE, AHEAD, 1)
  assert all(d is None or d[19] == 0 for *_, d in car.log) and car.speed == 0
  car.silent(8)
  assert car.parked()


def test_a_drive_that_stopped_listening_is_asked_again_and_goes_to_p():
  car = Car().begin().run()
  car.listens = False
  for _ in range(40):
    car.move(ACTIVE, BACK, 1)
  assert car.log[-1][3][19] == 0
  car.silent(8)
  assert car.parked()


def test_let_go_while_the_parking_brake_is_released_and_pressed_again():
  car = Car().begin()
  for _ in range(20):
    car.move(ACTIVE, BACK)
  assert car.log[-1][3][16] & 8 == 0
  car.run(BACK, 6)
  assert car.speed > .5


def test_without_the_parking_brake_in_p_it_still_comes_to_an_end():
  car = Car().begin().run()
  car.on_for = -10000
  car.silent(12)
  assert car.gear == P and car.cycle() == (None, None)


@pytest.mark.parametrize('ahead', [2, 8, 128])
def test_the_counter_keeps_its_distance_to_the_very_end(ahead):
  car = Car()
  car.ahead = ahead
  for i in range(40):
    assert car.move(ASK if i < 8 else ACTIVE, BACK, int(i > 25), b17=ahead)[0]
  for _ in range(200):
    car.move(ACTIVE, BACK, 1, b17=1)
  assert car.speed > .5
  car.silent(8)
  assert car.parked()
  assert not car.ask(0x16A, wish(ASK, BACK, b17=5))
