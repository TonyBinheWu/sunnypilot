"""Locks and the tailgate of the EV6: exactly these requests get out, in P and standing only."""
import itertools

import pytest

from opendbc.car.hyundai.values import HyundaiSafetyFlags as Flag
from opendbc.safety.tests.test_hyundai_park_hold import Car as HoldCar
from opendbc.safety.tests.test_hyundai_park_steer import PARK
from opendbc.safety.tests.test_hyundai_spas_piggyback import EV6

BODY = EV6 | int(Flag.CANFD_BODY) | int(Flag.EV_GAS)
OPEN, CLOSE = '0210030000000000', '0210010000000000'
LOCK, UNLOCK, GATE = '042fbc1003000000', '042fbc1103000000', '042fbc0903000000'
BACK = ['042fbc1000000000', '042fbc1100000000', '042fbc0900000000']


class Car(HoldCar):
  def __init__(self, flags=BODY):
    super().__init__(flags)

  def say(self, data, address=0x770):
    return self.ask(address, bytes.fromhex(data))

  def wait(self, seconds):
    for _ in range(round(seconds * 50)):
      self.cycle()


@pytest.mark.parametrize('command', [LOCK, UNLOCK, GATE])
def test_one_command_in_a_session(command):
  car = Car()
  assert not car.say(command) and not car.say(CLOSE)
  assert car.say(OPEN) and not car.say(OPEN)
  assert car.say(command)
  assert not any(car.say(c) for c in (LOCK, UNLOCK, GATE))
  assert all(car.say(c) for c in (*BACK, CLOSE))
  car.wait(1.9)
  assert not car.say(OPEN)
  car.wait(.2)
  assert car.say(OPEN)
  car.wait(4.1)
  assert not car.say(command) and car.say(CLOSE)


def test_only_in_p_standing_without_openpilot():
  for change in ({'gear': 5}, {'gear': 7}, {'gear': 6}, {'speed': .1}):
    car = Car()
    assert car.say(OPEN)
    for name, value in change.items():
      setattr(car, name, value)
    car.cycle()
    assert not car.say(UNLOCK) and car.say(CLOSE)
    car.wait(2.2)
    assert not car.say(OPEN)
  for mute in (0x35, 0xA0):
    car = Car()
    car.mute.add(mute)
    car.wait(.2)
    assert not car.say(OPEN)
  car = Car()
  car.s.set_controls_allowed(True)
  assert not car.say(OPEN)


def test_no_other_request_gets_out():
  car = Car()
  assert car.say(OPEN)
  for service, high, low, how in itertools.product((0x22, 0x2E, 0x2F, 0x31, 0x27, 0x14), (0xBC, 0xB0), range(256), (0, 1, 2, 3)):
    data = bytes((4, service, high, low, how, 0, 0, 0)).hex()
    if data not in (LOCK, UNLOCK, GATE, *BACK):
      assert not car.say(data), data
  for data in ('0211010000000000', '0210020000000000', '0227010000000000', '0210030000000001', '052fbc1003000000',
               '042fbc1003010000', '0328030100000000'):
    assert not car.say(data), data
  for address in (0x7A0, 0x7B3, 0x7D0, 0x7E4, 0x7DF, 0x771, 0x700):
    assert not car.say(OPEN, address) and not car.say(UNLOCK, address)
  assert car.say(UNLOCK)


def test_nothing_without_its_own_switch():
  for flags in (EV6 | int(Flag.EV_GAS), PARK):
    car = Car(flags)
    assert not any(car.say(c) for c in (OPEN, CLOSE, LOCK, UNLOCK, GATE, *BACK))
  # the parking computer is not opened by it
  assert not Car().say(OPEN, 0x7B1)
