"""Asking the EV6 for control in P and holding it still: what the Panda sends, and that nothing else can get out."""
import pytest

from opendbc.car.hyundai.spas import checksum
from opendbc.car.hyundai.values import HyundaiSafetyFlags as Flag
from opendbc.safety.tests.libsafety import libsafety_py
from opendbc.safety.tests.test_hyundai_park_steer import PARK, STOCK, Car as SteerCar, sealed, told, wish as steer_wish
from opendbc.safety.tests.test_hyundai_spas_piggyback import NEUTRAL, lever

ASK, ACTIVE = 4, 5
DRIVE = bytes.fromhex('00000026810400030000000000000013000060' + '00100000000000000000000000')  # 0x16A, byte 16 is the lamp and stays 0 here


def wish(state, **other):
  data = bytearray(32)
  data[15] = state
  for at, value in other.items():
    data[int(at[1:])] = value
  return sealed(0x16A, data)


class Car(SteerCar):
  def __init__(self, flags=PARK):
    self.drive = bytearray(DRIVE)
    super().__init__(flags)
    self.gear, self.angle = 0, 1.3
    for _ in range(3):
      self.cycle()

  def frame(self, address, data):
    packet, out = libsafety_py.make_CANPacket(address, 0, sealed(address, data)), libsafety_py.make_CANPacket(0, 0, bytes(8))
    self.s.safety_rx_hook(packet)
    if not self.s.hyundai_spas_piggyback_release(packet, out):
      return None
    assert out[0].addr == address and out[0].bus == 0
    return bytes(out[0].data[0:len(data)])

  def cycle(self, **kw):
    self.advance(20000)
    self.n = (self.n + 1) % 256
    self.rx(0x3C1, lever(NEUTRAL))
    self.body()
    steer, drive = bytearray(STOCK), bytearray(self.drive)
    steer[2] = drive[2] = self.n
    steer[11] = self.state << 2
    return self.frame(0x165, steer), self.frame(0x16A, drive)

  def hold(self, state, **other):
    return self.ask(0x16A, wish(state, **other)), self.cycle()


def test_the_way_the_car_begins_its_own_parking():
  car = Car()
  assert car.cycle() == (None, None)
  for i in range(60):
    state = ASK if i < 8 else ACTIVE
    allowed, (steer, drive) = car.hold(state)
    assert allowed and steer and drive
    for address, data in ((0x165, steer), (0x16A, drive)):
      assert int.from_bytes(data[:2], 'little') == checksum(address, data) and data[2] == (car.n + 1) % 256
    assert told(steer) == (state, 1.3) and steer[3:11] == STOCK[3:11] and steer[14:] == STOCK[14:]
    assert drive[15] == 0x10 | state and drive[18] & 7 == (0 if state == ASK else 6)
    assert drive[16] == 0 and drive[19] == 0 and drive[20] & 15 == 0 and drive[21] == 0  # no gear, no speed, no pedal
    assert drive[3:15] == DRIVE[3:15] and drive[22:] == DRIVE[22:]
  assert [car.cycle() for _ in range(4)][-1] == (None, None)


def test_ten_seconds_at_most_and_a_pause():
  car = Car()
  sent = [bool(car.hold(ASK if i < 5 else ACTIVE)[1][1]) for i in range(600)]
  assert 498 <= sum(sent) <= 501 and not any(sent[501:])
  for _ in range(45):
    car.cycle()
  assert all(car.hold(ASK)[1])
  for _ in range(4):
    car.cycle()
  for _ in range(40):
    assert car.hold(ASK)[1] == (None, None)  # not within a second


@pytest.mark.parametrize('ahead,given', [(0, 1), (1, 1), (2, 2), (8, 8), (128, 128)])
def test_how_far_the_counter_is_ahead(ahead, given):
  car = Car()
  for i in range(20):
    steer, drive = car.hold(ASK if i < 5 else ACTIVE, b17=ahead if i < 15 else 1)[1]  # never changed in the middle
    assert steer[2] == drive[2] == (car.n + given) % 256 and drive[17] == DRIVE[17]


@pytest.mark.parametrize('ahead', [3, 4, 7, 16, 127, 129, 255])
def test_no_other_distance(ahead):
  assert not Car().ask(0x16A, wish(ASK, b17=ahead))


SEND_ONLY = bytes.fromhex('0328010100000000')
OPEN, QUIET, BACK, DEFAULT = (bytes.fromhex(x) for x in ('0210030000000000', '0328030100000000', '0328000100000000', '0210010000000000'))


def test_the_parking_ecu_may_be_asked_to_be_quiet_in_p_for_a_moment():
  car = Car()
  assert not car.ask(0x7B1, QUIET) and not car.ask(0x7B1, BACK)
  assert car.ask(0x7B1, OPEN) and car.ask(0x7B1, QUIET) and car.ask(0x7B1, SEND_ONLY) and not car.ask(0x7B1, OPEN)
  for _ in range(205):
    car.cycle()
  assert not car.ask(0x7B1, QUIET) and not car.ask(0x7B1, SEND_ONLY)
  car.gear = 5
  car.cycle()
  assert car.ask(0x7B1, BACK) and car.ask(0x7B1, DEFAULT)  # the way back is always open
  assert not car.ask(0x7B1, OPEN)
  for data in ('023e800000000000', '0328020100000000', '0328010200000000', '0327010100000000', '0227010000000000', '0211010000000000', '0210020000000000', '0210030000000001', '0328830100000000'):
    assert not car.ask(0x7B1, bytes.fromhex(data))


@pytest.mark.parametrize('name,value', [('gear', 5), ('speed', .04), ('torque', 600), ('doors', '2712100000000000')])
def test_not_asked_to_be_quiet_otherwise(name, value):
  car = Car()
  setattr(car, name, value)
  for _ in range(12):
    car.cycle()
  assert not car.ask(0x7B1, OPEN)
  assert not Car(PARK & ~int(Flag.CANFD_PARK_STEER)).ask(0x7B1, OPEN)


def test_it_has_to_ask_first_and_again_after_a_gap():
  car = Car()
  assert car.hold(ACTIVE)[1] == (None, None)
  car = Car()
  assert all(car.hold(ASK)[1]) and all(car.hold(ACTIVE)[1])
  for _ in range(4):
    car.cycle()
  assert car.hold(ACTIVE)[1] == (None, None) and car.hold(ASK)[1] == (None, None)


@pytest.mark.parametrize('byte', [b for b in range(2, 32) if b not in (15, 17)])
@pytest.mark.parametrize('value', [1, 2, 4, 0x60, 0xFF])
def test_the_host_names_nothing_but_the_state(byte, value):
  car = Car()
  assert all(car.hold(ASK)[1])
  assert not car.ask(0x16A, wish(ASK, **{f'b{byte}': value}))
  assert car.cycle() == (None, None)  # the good one before it is gone too


@pytest.mark.parametrize('state', [1, 2, 3, 6, 7, 0x14, 0x15, 0xFF])
def test_no_other_state(state):
  car = Car()
  assert not car.ask(0x16A, wish(state)) and car.cycle() == (None, None)


@pytest.mark.parametrize('name,value', [('gear', 5), ('gear', 7), ('gear', 6), ('speed', .04), ('speed', 3.), ('torque', 600), ('torque', -400),
                                        ('state', 4), ('state', 5), ('state', 0), ('doors', '2712100000000000'),
                                        ('doors', '2712100100040000'), ('doors', '2712100000040001')])
def test_what_ends_it(name, value):
  car = Car()
  for i in range(10):
    assert all(car.hold(ASK if i < 4 else ACTIVE)[1])
  setattr(car, name, value)
  sent = [car.hold(ACTIVE)[1] for _ in range(12 if name == 'doors' else 2)]
  assert sent[-1] == (None, None)
  setattr(car, name, getattr(Car, name, None) or {'gear': 0, 'speed': 0., 'torque': 0, 'state': 3, 'doors': '2712100000040000'}[name])
  assert car.hold(ACTIVE)[1] == (None, None)


@pytest.mark.parametrize('byte,value', [(15, 0x14), (15, 0x15), (15, 0x10), (16, 1), (16, 2), (16, 4), (16, 0x60),
                                        (18, 5), (18, 6), (19, 100), (20, 0x11), (21, 2)])
def test_never_beside_what_the_parking_ecu_does_itself(byte, value):
  car = Car()
  car.drive[byte] = value
  assert car.hold(ASK)[1][1] is None
  assert car.hold(ASK)[1][1] is None


@pytest.mark.parametrize('address', [0x35, 0xA0, 0x125, 0xEA])
def test_without_what_it_has_to_know(address):
  car = Car()
  assert all(car.hold(ASK)[1])
  car.mute.add(address)
  assert [car.hold(ACTIVE)[1] for _ in range(6)][-1] == (None, None)


def test_not_while_openpilot_is_in_control_and_not_without_the_switch():
  car = Car()
  car.s.set_controls_allowed(True)
  assert not car.hold(ASK)[0]
  car = Car(PARK & ~int(Flag.CANFD_PARK_STEER))
  assert not car.hold(ASK)[0] and car.cycle() == (None, None)


def test_the_lamp_and_the_steering_wait_meanwhile():
  car = Car()
  assert all(car.hold(ASK)[1])
  assert car.lamp() == (False, False)
  assert not car.ask(0x165, steer_wish(ASK, 1.3))
  for _ in range(5):
    car.cycle()
  assert car.lamp() == (True, True)


def test_a_damaged_wish_or_stock_frame():
  car = Car()
  data = bytearray(wish(ASK))
  data[0] ^= 1
  assert not car.ask(0x16A, data)
  assert all(car.hold(ASK)[1])
  car.ask(0x16A, wish(ACTIVE))
  car.advance(20000)
  broken = bytearray(sealed(0x16A, DRIVE))
  broken[30] ^= 1
  packet, out = libsafety_py.make_CANPacket(0x16A, 0, bytes(broken)), libsafety_py.make_CANPacket(0, 0, bytes(8))
  assert not car.s.hyundai_spas_piggyback_release(packet, out)


@pytest.mark.parametrize('address', [0x4CC, 0x63E, 0x640, 0x4E8])
def test_the_turn_page_of_the_cluster(address):
  def sent(car, bus=0, length=8):
    return bool(car.s.safety_tx_hook(libsafety_py.make_CANPacket(address, bus, bytes(length))))
  car = Car()
  assert sent(car) and not sent(car, 1) and not sent(car, 2) and not sent(car, 0, 16)
  assert not car.s.get_controls_allowed()  # nothing is unlocked by it
  assert not sent(Car(PARK & ~int(Flag.CANFD_PARK_STEER)))  # every other car
