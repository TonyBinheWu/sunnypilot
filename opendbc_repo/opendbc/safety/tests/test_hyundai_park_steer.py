"""The steering wheel by the parking ECU's message: what the Panda sends, and everything that keeps it back."""
import pytest

from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum
from opendbc.car.hyundai.spas import frame
from opendbc.car.hyundai.values import HyundaiSafetyFlags as Flag
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_hyundai_spas_piggyback import EV6, NEUTRAL, Car as LampCar, lever

ASK, STEER = 4, 5
PARK = EV6 | int(Flag.CANFD_PARK_STEER)
STOCK = bytes.fromhex('00000049000000000000000c000002000000000000000000')  # bytes 3 to 23 as recorded while the sensors are on


def sealed(address, data):
  data = bytearray(data)
  data[:2] = hkg_can_fd_checksum(address, None, data).to_bytes(2, 'little')
  return bytes(data)


def wish(state, angle, **other):
  data = bytearray(24)
  data[11] = state << 2
  data[12:14] = round(angle * 10).to_bytes(2, 'little', signed=True)
  for at, value in other.items():
    data[int(at[1:])] = value
  return sealed(0x165, data)


class Car(LampCar):
  """20 ms at a time: what the car sends, then its parking ECU"""
  def __init__(self, flags=PARK):
    self.angle, self.speed, self.gear, self.torque, self.doors, self.mute, self.state = 0., 0., 5, 0, '2712100000040000', set(), 3
    super().__init__(flags)

  def rx(self, address, data, bus=0):
    if address not in self.mute:
      self.s.safety_rx_hook(libsafety_py.make_CANPacket(address, bus, bytes(data)))

  def body(self):
    wheel, slow, gear, mdps = bytearray(16), bytearray(24), bytearray(32), bytearray(24)
    wheel[2] = slow[2] = gear[2] = mdps[2] = self.n
    wheel[3:5] = round(self.angle * 10).to_bytes(2, 'little', signed=True)
    for i in range(8, 16, 2):
      slow[i:i+2] = round(self.speed * 32).to_bytes(2, 'little')
    gear[24] = self.gear
    mdps[10:12] = (self.torque + 4095).to_bytes(2, 'little')
    for address, data in ((0x125, wheel), (0xA0, slow), (0x35, gear), (0xEA, mdps)):
      self.rx(address, sealed(address, data))
    if self.n % 10 == 0:
      self.rx(0x411, bytes.fromhex(self.doors))

  def cycle(self, **kw):
    self.advance(20000)
    self.n = (self.n + 1) % 256
    self.rx(0x3C1, lever(NEUTRAL))
    self.body()
    data = bytearray(STOCK)
    data[2], data[11] = self.n, self.state << 2
    packet, out = libsafety_py.make_CANPacket(0x165, 0, sealed(0x165, data)), libsafety_py.make_CANPacket(0, 0, bytes(8))
    self.s.safety_rx_hook(packet)
    sent = bytes(out[0].data[0:24]) if self.s.hyundai_spas_piggyback_release(packet, out) else None
    return sent, self.stock(0x16A, **kw)

  def steer(self, state, angle, **other):
    allowed = self.ask(0x165, wish(state, angle, **other))
    return allowed, self.cycle()[0]

  def start(self):
    for _ in range(3):
      allowed, sent = self.steer(ASK, self.angle)
      assert allowed and told(sent)[0] == ASK
    return self


def told(data):
  return data[11] >> 2 & 7, int.from_bytes(data[12:14], 'little', signed=True) / 10


@pytest.mark.parametrize('side', [1, -1])
@pytest.mark.parametrize('gear', [5, 7])
def test_the_wheel_goes_where_it_is_told_in_d_and_r(side, gear):
  car = Car()
  car.gear = gear
  car.start()
  for i in range(1, 101):
    allowed, sent = car.steer(STEER, side * i * .4)
    assert allowed and told(sent) == (STEER, pytest.approx(side * i * .4, abs=.06))
    assert sent == sealed(0x165, sent) and sent[2] == (car.n + 1) % 256
    # Everything else stays as the parking ECU says it
    assert sent[3:11] == STOCK[3:11] and sent[11] & ~0x1C == STOCK[11] & ~0x1C and sent[14:] == STOCK[14:]
    car.angle = told(sent)[1]


def test_a_step_is_cut_to_150_degrees_a_second():
  car = Car().start()
  for i in range(1, 11):
    assert told(car.steer(STEER, 30.)[1]) == (STEER, pytest.approx(3. * i))


def test_it_never_runs_away_from_the_wheel():
  car = Car().start()
  sent = [car.steer(STEER, 200.)[1] for _ in range(30)]  # the wheel does not follow
  assert all(told(x)[1] <= 40. for x in sent if x) and sent[-1] is None


def test_430_degrees_at_most():
  car = Car()
  car.angle = 429.
  for _ in range(3):
    car.steer(ASK, 429.)
  assert told(car.steer(STEER, 430.)[1]) == (STEER, 430.)
  assert not car.ask(0x165, wish(STEER, 430.1)) and not car.ask(0x165, wish(STEER, -430.1))


def test_it_has_to_ask_first_from_where_the_wheel_is():
  car = Car()
  assert car.steer(STEER, 0.)[1] is None
  assert car.steer(ASK, 2.5)[1] is None
  assert told(car.steer(ASK, 1.9)[1]) == (ASK, 1.9)
  assert told(car.steer(STEER, 1.9)[1]) == (STEER, 1.9)


def test_one_late_frame_is_bridged_and_a_longer_gap_ends_it():
  car = Car().start()
  car.steer(STEER, 1.)
  assert told(car.cycle()[0]) == (STEER, 1.)
  assert [car.cycle()[0] for _ in range(4)][-2:] == [None, None]
  assert car.steer(STEER, 1.)[1] is None  # it has to ask again
  assert told(car.steer(ASK, 0.)[1]) == (ASK, 0.)


@pytest.mark.parametrize('name,value', [('speed', 5.1), ('gear', 0), ('gear', 6), ('torque', 600), ('torque', -600), ('state', 4), ('state', 5), ('state', 0),
                                        ('doors', '2712100000000000'), ('doors', '2712100100040000'), ('doors', '2712100004040000'),
                                        ('doors', '2712100000041000'), ('doors', '2712100000040001')])
def test_what_ends_it(name, value):
  car = Car().start()
  assert car.steer(STEER, .5)[1]
  setattr(car, name, value)
  sent = [car.steer(STEER, .5)[1] for _ in range(12 if name == 'doors' else 1)]
  assert sent[-1] is None
  assert car.steer(STEER, .5)[1] is None


def test_slow_enough_is_5_km_h():
  car = Car()
  car.speed = 5.
  assert car.start().steer(STEER, 1.)[1]


def test_hands_on_the_wheel_for_a_while_end_it_and_a_short_push_does_not():
  car = Car().start()
  car.torque = 400
  assert all(car.steer(STEER, .5)[1] for _ in range(15))
  car.torque = 100
  assert all(car.steer(STEER, .5)[1] for _ in range(5))
  car.torque = -400
  sent = [car.steer(STEER, .5)[1] for _ in range(30)]
  assert sent[10] and sent[-1] is None


@pytest.mark.parametrize('address', [0x125, 0xA0, 0x35, 0xEA, 0x411])
def test_without_news_of_the_car_it_ends(address):
  car = Car().start()
  car.mute = {address}
  sent = [car.steer(STEER, .5)[1] for _ in range(40)]
  assert sent[2] and sent[-1] is None
  fresh = Car()
  fresh.s.init_tests()
  silent = Car.__new__(Car)
  silent.__dict__.update(angle=0., speed=0., gear=5, torque=0, doors='2712100000040000', mute={address}, state=3)
  LampCar.__init__(silent, PARK)
  assert silent.steer(ASK, 0.) == (False, None)  # never heard


def test_not_while_openpilot_controls_the_car():
  car = Car().start()
  car.s.set_controls_allowed(True)
  assert car.steer(STEER, .5) == (False, None)
  car.s.set_controls_allowed(False)
  car = Car(PARK | int(Flag.CANFD_ALWAYS_LATERAL)).start()
  lfa = bytearray(16)
  lfa[5:7] = (1024 << 1).to_bytes(2, 'little')
  lfa[6] |= 1 << 4  # the steering request
  car.s.safety_tx_hook(libsafety_py.make_CANPacket(0x12A, 0, sealed(0x12A, lfa)))
  assert car.steer(STEER, .5) == (False, None)


@pytest.mark.parametrize('flags', [EV6, PARK & ~int(Flag.CANFD_SPAS_PIGGYBACK), PARK & ~int(Flag.EV_GAS), PARK & ~int(Flag.CAMERA_SCC)])
def test_off_without_its_own_flag_and_the_right_car(flags):
  car = Car(flags)
  assert car.steer(ASK, 0.) == (False, None) and car.steer(STEER, 0.) == (False, None)


@pytest.mark.parametrize('at', [2, 3, 4, 5, 8, 10, 14, 15, 23])
def test_nothing_else_of_the_parking_ecu_can_be_asked_for(at):
  car = Car().start()
  assert not car.ask(0x165, wish(STEER, .5, **{f'b{at}': 1}))
  assert car.cycle()[0] is None


@pytest.mark.parametrize('state', [1, 2, 3, 6, 7])
def test_no_other_state(state):
  assert not Car().start().ask(0x165, wish(state, 0.))


def test_wrong_checksum_length_and_bus():
  car = Car()
  good = wish(ASK, 0.)
  assert not car.ask(0x165, bytes([good[0] ^ 1]) + good[1:]) and not car.ask(0x165, good, 1) and not car.ask(0x165, good[:16])


def test_lamp_and_wheel_never_share_the_message():
  car = Car()
  assert car.lamp() == (True, True)
  car.cycle()
  car.start()
  assert car.ask(0x165, frame(0x165, 0, None, 0).dat) is False
  car.ask(0x165, wish(STEER, .5))
  assert told(car.cycle()[0]) == (STEER, .5)


def test_two_minutes_at_most():
  car = Car().start()
  sent = [car.steer(STEER, 0.)[1] is not None for _ in range(6100)]
  assert all(sent[:5900]) and not any(sent[6050:])


def test_a_new_start_of_the_safety_mode_forgets_everything():
  Car().start()
  other = Car(EV6)
  assert other.steer(STEER, .5) == (False, None)
