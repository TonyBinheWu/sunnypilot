"""Turn signal behind the stock frames of the parking ECU: what the Panda sends, and when it does not."""
import pytest

from opendbc.car.hyundai.spas import APRK, DEFAULT, DISABLE, ENABLE, EXTENDED, PRESENT, SPAS, checksum, frame
from opendbc.car.hyundai.values import HyundaiSafetyFlags as Flag
from opendbc.car.structs import CarParams
from opendbc.safety.tests.libsafety import libsafety_py

NEUTRAL, LEVER = bytes.fromhex('12b0000000000000'), bytes.fromhex('9ec0004000000000')
EV6 = int(Flag.EV_GAS | Flag.LONG | Flag.CAMERA_SCC | Flag.CANFD_LKA_STEERING | Flag.CANFD_SPAS_BLINKERS | Flag.CANFD_SPAS_PIGGYBACK)


def lever(data):
  crc = 0
  for b in data[1:]:
    crc ^= b
    for _ in range(8):
      crc = ((crc << 1) ^ (0x1d if crc & 0x80 else 0)) & 255
  return bytes([crc ^ 0x65]) + data[1:]


class Car:
  def __init__(self, flags=EV6):
    self.s, self.t, self.n = libsafety_py.libsafety, 1_000_000, 0
    assert self.s.set_safety_hooks(CarParams.SafetyModel.hyundaiCanfd, flags) == 0
    self.s.init_tests()
    self.s.set_timer(self.t)
    self.warm()

  def advance(self, us):
    self.t += us
    self.s.set_timer(self.t)

  def stock(self, address=0x16A, *, counter=None, direction=None, bus=0, damage=False):
    data = bytearray(frame(address, self.n if counter is None else counter, direction, bus).dat)
    if damage:
      data[20] ^= 1
    packet, out = libsafety_py.make_CANPacket(address, bus, bytes(data)), libsafety_py.make_CANPacket(0, 0, bytes(8))
    self.s.safety_rx_hook(packet)
    if self.s.hyundai_spas_piggyback_release(packet, out):
      size = SPAS[out[0].addr]
      return out[0].addr, out[0].bus, bytes(out[0].data[0:size])
    return None

  def cycle(self, **kw):
    self.advance(20000)
    self.n = (self.n + 1) % 256
    self.s.safety_rx_hook(libsafety_py.make_CANPacket(0x3C1, 0, lever(NEUTRAL)))
    return self.stock(0x165), self.stock(0x16A, **kw)

  def warm(self):
    for _ in range(12):
      assert self.cycle() == (None, None)

  def ask(self, address, data, bus=0):
    allowed = bool(self.s.safety_tx_hook(libsafety_py.make_CANPacket(address, bus, bytes(data))))
    return allowed

  def lamp(self, side='left'):
    return self.ask(0x165, frame(0x165, 0, None, 0).dat), self.ask(0x16A, frame(0x16A, 0, side, 0).dat)


@pytest.mark.parametrize('side', ['left', 'right'])
def test_the_lamp_goes_out_once_behind_each_stock_frame_and_continues_its_counter(side):
  car = Car()
  for _ in range(300):
    assert car.lamp(side) == (True, True)
    assert car.lamp(side) == (True, True)  # twice as often as the ECU sends
    first, second = car.cycle()
    assert first == (0x165, 0, frame(0x165, 0, None, 0).dat)
    assert second == (0x16A, 0, frame(0x16A, (car.n + 1) % 256, side, 0).dat)
  assert car.cycle() == (None, None)


def test_a_wish_is_dropped_after_50_ms():
  car = Car()
  car.lamp()
  car.advance(50000)
  assert car.stock(0x165) is None and car.stock(0x16A) is None


@pytest.mark.parametrize('byte,value', [(2, 1), (3, 1), (16, 0), (16, 0x20), (16, 0xA0), (16, 0xE0), (16, 0x61), (17, 0x60), (31, 1)])
def test_nothing_but_a_lamp_can_be_asked_for(byte, value):
  car = Car()
  car.lamp()
  data = bytearray(frame(0x16A, 0, 'left', 0).dat)
  data[byte] = value
  data[:2] = checksum(0x16A, data).to_bytes(2, 'little')
  assert not car.ask(0x16A, data)
  assert car.cycle()[1] is None  # the good one before it is gone too


def test_wrong_length_checksum_and_bus_are_refused():
  car = Car()
  good = frame(0x16A, 0, 'left', 0).dat
  for data, bus in ((good[:24], 0), (bytes([good[0] ^ 1]) + good[1:], 0), (good, 1), (good, 2)):
    assert not car.ask(0x16A, data, bus)
  steering = bytearray(frame(0x165, 0, None, 0).dat)
  steering[5] = 1
  steering[:2] = checksum(0x165, steering).to_bytes(2, 'little')
  assert not car.ask(0x165, steering)
  assert car.cycle() == (None, None)


def test_the_parking_ecu_is_never_asked_for_anything():
  car = Car()
  for data in (EXTENDED, DISABLE, ENABLE, DEFAULT, PRESENT, bytes.fromhex('0328830100000000')):
    assert not car.ask(APRK, data)
  assert not car.ask(0x3C1, lever(LEVER))


@pytest.mark.parametrize('cause', ['lever', 'stock_signal', 'damaged', 'silent', 'lever_unknown', 'relay', 'other_bus', 'other_mode'])
def test_what_keeps_it_back(cause):
  car = Car()
  assert car.lamp() == (True, True)
  car.advance(5000)
  if cause == 'lever':
    car.s.safety_rx_hook(libsafety_py.make_CANPacket(0x3C1, 0, lever(LEVER)))
  elif cause == 'relay':
    car.s.set_relay_malfunction(True)
  elif cause == 'other_mode':
    car.s.set_safety_hooks(CarParams.SafetyModel.noOutput, 0)
  elif cause == 'silent':
    car.advance(110000)
    assert car.lamp() == (False, False)
  elif cause == 'lever_unknown':
    for i in range(30):  # the ECU goes on, but the lever is not heard any more
      car.advance(20000)
      car.n = (car.n + 1) % 256
      car.stock(0x165)
      car.stock(0x16A)
    assert car.lamp() == (False, False)
  car.n = (car.n + 1) % 256
  kw = {'stock_signal': {'direction': 'right'}, 'damaged': {'damage': True}, 'other_bus': {'bus': 1}}.get(cause, {})
  assert car.stock(0x16A, **kw) is None
  car.s.set_relay_malfunction(False)


def test_a_lamp_lasts_five_minutes_at_most_and_needs_a_pause():
  car = Car()
  assert car.lamp() == (True, True)
  for _ in range(1600):  # 304 s of asking without a pause
    car.advance(190000)
    car.lamp()
  for _ in range(12):
    car.cycle()
    allowed = car.lamp()
  assert allowed == (False, False)
  for _ in range(5):
    assert car.lamp() == (False, False)
    car.cycle()
  for _ in range(12):
    car.cycle()
  assert car.lamp() == (True, True)


@pytest.mark.parametrize('flags', [EV6 & ~int(Flag.CANFD_SPAS_PIGGYBACK), EV6 & ~int(Flag.CANFD_SPAS_BLINKERS), EV6 & ~int(Flag.CAMERA_SCC)])
def test_not_without_its_flags(flags):
  car = Car(flags)
  assert not car.ask(0x16A, frame(0x16A, 0, 'left', 0).dat)
  assert car.cycle() == (None, None)
