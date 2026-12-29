"""Shortcuts in the 100 Hz loop have to give what the general functions gave."""
import enum
import itertools
import random
from types import SimpleNamespace

import numpy as np

from opendbc.can import CANParser
from opendbc.car import _clip, apply_driver_steer_torque_limits
from opendbc.car.hyundai.carcontroller import HyundaiJerk
from opendbc.car.hyundai.values import HyundaiExtFlags, HyundaiFlags


def reference(apply_torque, last, driver_torque, limits):
  driver_max = limits.STEER_MAX + (limits.STEER_DRIVER_ALLOWANCE + driver_torque * limits.STEER_DRIVER_FACTOR) * limits.STEER_DRIVER_MULTIPLIER
  driver_min = -limits.STEER_MAX + (-limits.STEER_DRIVER_ALLOWANCE + driver_torque * limits.STEER_DRIVER_FACTOR) * limits.STEER_DRIVER_MULTIPLIER
  torque = np.clip(apply_torque, min(max(-limits.STEER_MAX, driver_min), 0), max(min(limits.STEER_MAX, driver_max), 0))
  if last > 0:
    torque = np.clip(torque, max(last - limits.STEER_DELTA_DOWN, -limits.STEER_DELTA_UP), last + limits.STEER_DELTA_UP)
  else:
    torque = np.clip(torque, last - limits.STEER_DELTA_UP, min(last + limits.STEER_DELTA_DOWN, limits.STEER_DELTA_UP))
  return int(round(float(torque)))


def test_torque_limits_match_numpy():
  rng = random.Random(4)
  for _ in range(30_000):
    limits = SimpleNamespace(STEER_MAX=rng.randint(100, 512), STEER_DRIVER_ALLOWANCE=rng.randint(0, 350), STEER_DRIVER_FACTOR=1,
                             STEER_DRIVER_MULTIPLIER=rng.randint(1, 3), STEER_DELTA_UP=rng.randint(1, 10), STEER_DELTA_DOWN=rng.randint(1, 10))
    args = rng.randint(-600, 600), rng.randint(-520, 520), rng.choice((rng.randint(-900, 900), rng.uniform(-900, 900)))
    result = apply_driver_steer_torque_limits(*args, limits)
    assert type(result) is int and result == reference(*args, limits)
  values = -3, -1.5, 0, 1.5, 3, float('nan')
  for value, lower, upper in itertools.product(values, values[:-1], values[:-1]):
    np.testing.assert_equal(float(_clip(value, lower, upper)), float(np.clip(value, lower, upper)))


def test_flag_tests_give_the_same_integers():
  for flags in (HyundaiFlags, HyundaiExtFlags):
    for flag in flags:
      for number in (0, flag.value, 0xFFFFFFFF, 0xFFFFFFFF & ~flag.value):
        assert number & flag == flag & number == number & flag.value == enum.IntFlag.__and__(flag, number)
      assert (0xFFFFFFFF & ~flag) & flag == 0
      assert flags(flag.value) is flag and flags[flag.name] is flag


def test_unknown_message_is_still_added_on_first_use():
  parser = CANParser('hyundai_canfd_generated', [], 0)
  assert parser.vl['CRUISE_BUTTONS']['LEFT_PADDLE'] == 0
  assert parser.vl[0x1cf] is parser.vl['CRUISE_BUTTONS'] and parser.addresses == {0x1cf}


def test_bus_timeout_still_needs_half_a_second_of_silence():
  parser = CANParser('hyundai_canfd_generated', [('CRUISE_BUTTONS', 50)], 0)
  parser.update([(1_000_000_000, [(0x1cf, bytes.fromhex('d170002000010000'), 0)])])
  assert not parser.bus_timeout
  timeout = min(500_000_000, parser.message_states[0x1cf].timeout_threshold)
  parser.update([(1_000_000_000 + int(timeout), [])])
  assert not parser.bus_timeout
  parser.update([(1_000_000_001 + int(timeout), [])])
  assert parser.bus_timeout


def test_carrot_cruise_setting_takes_effect_within_a_tenth_of_a_second():
  controller, reads = HyundaiJerk(), []
  setting = {'CarrotCruiseDecel': 20., 'CarrotCruiseAtcDecel': -1.}
  controller.params = SimpleNamespace(get_float=lambda key: reads.append(key) or setting[key])
  cc = SimpleNamespace(cruiseControl=SimpleNamespace(override=False))
  cs = SimpleNamespace(softHoldActive=0, out=SimpleNamespace(carrotCruise=1, vEgo=20., aEgo=0.))
  hud = SimpleNamespace(atcDistance=0)
  controller.check_carrot_cruise(cc, cs, hud, False, 0., 0.)
  assert controller.carrot_cruise == 2 and len(reads) == 2
  setting['CarrotCruiseDecel'] = -1.
  modes = []
  for _ in range(10):
    controller.check_carrot_cruise(cc, cs, hud, False, 0., 0.)
    modes.append(controller.carrot_cruise)
  assert modes[-1] == 1 and len(reads) == 4
