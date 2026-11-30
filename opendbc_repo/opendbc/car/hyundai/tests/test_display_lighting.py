import pytest

from opendbc.can import CANParser, CANPacker
from opendbc.car.common.display_lamps import brake_lamp_state, fresh_lamp_signals
from opendbc.car.hyundai.lighting import classic_lighting_state


STAMP = 1_000_000_000
BRAKES = [
  ("hyundai_canfd_generated", 0x175, 24, "BrakeLight"),
  ("hyundai_kia_generic", 0x394, 8, "BrakeLight"),
  ("tesla_model3_party", 0x145, 8, "ESP_brakeLamp"),
]


@pytest.mark.parametrize(("dbc", "address", "size", "signal"), BRAKES)
def test_brake_lamp_expires_with_a_frozen_parser_and_recovers(dbc, address, size, signal):
  cp = CANParser(dbc, [(address, 50)], 0)
  packer = CANPacker(dbc)

  def read(now):
    return brake_lamp_state(cp, address, size, signal, now_ns=now)

  assert read(STAMP) == "unknown"  # A registered message initially contains zeroes.
  for offset, (value, expected) in enumerate([(0, "off"), (1, "on")]):
    when = STAMP + offset * 20_000_000
    cp.update([(when, [packer.make_can_msg(address, 0, {signal: value})])])
    assert read(when) == expected
  assert read(when - 1) == "unknown"
  assert read(when + 499_999_999) == "on"
  assert read(when + 500_000_000) == "unknown"
  # An empty update can declare a bus timeout before the lamp reaches its TTL.
  cp.update([(when + 250_000_000, [])])
  assert cp.bus_timeout and read(when + 250_000_000) == "unknown"
  when += 1_000_000_000
  cp.update([(when, [packer.make_can_msg(address, 0, {signal: 0})])])
  assert read(when) == "off"
  correct = cp.dat[address]
  for payload in (correct[:-1], correct + b"\x00"):
    cp.dat[address] = payload
    assert read(when) == "unknown"


@pytest.mark.parametrize("reserved", [2, 3])
def test_canfd_reserved_brake_is_unknown(reserved):
  dbc, address, size, signal = BRAKES[0]
  cp = CANParser(dbc, [(address, 50)], 0)
  cp.update([(STAMP, [CANPacker(dbc).make_can_msg(address, 0, {signal: reserved})])])
  assert cp.vl[address][signal] == reserved
  assert brake_lamp_state(cp, address, size, signal, now_ns=STAMP) == "unknown"


def test_an_invalid_canfd_checksum_does_not_refresh_the_last_good_brake():
  dbc, address, size, signal = BRAKES[0]
  cp, packer = CANParser(dbc, [(address, 50)], 0), CANPacker(dbc)
  cp.update([(STAMP, [packer.make_can_msg(address, 0, {signal: 1})])])
  _, payload, bus = packer.make_can_msg(address, 0, {signal: 0})
  corrupted = bytes([payload[0] ^ 1, *payload[1:]])
  assert cp.update([(STAMP + 490_000_000, [(address, corrupted, bus)])]) == set()
  assert brake_lamp_state(cp, address, size, signal, now_ns=STAMP + 499_999_999) == "on"
  assert brake_lamp_state(cp, address, size, signal, now_ns=STAMP + 500_000_000) == "unknown"


def test_classic_beams_and_turns_require_independent_binary_reports():
  dbc, address = "hyundai_kia_generic", 0x541
  cp, packer = CANParser(dbc, [(address, 50)], 0), CANPacker(dbc)
  left, right = "CF_Gway_TurnSigLh", "CF_Gway_TurnSigRh"
  low, high = "CF_Gway_HeadLampLow", "CF_Gway_HeadLampHigh"

  def report(when, values):
    cp.update([(when, [packer.make_can_msg(address, 0, values)])])

  assert classic_lighting_state(cp, now_ns=STAMP) == (False, False, False)
  report(STAMP, {left: 1, right: 0, low: 1, high: 0})
  assert classic_lighting_state(cp, now_ns=STAMP) == (True, True, False)
  assert fresh_lamp_signals(cp, address, 8, left, right, now_ns=STAMP)
  assert classic_lighting_state(cp, now_ns=STAMP + 500_000_000) == (False, False, False)
  assert not fresh_lamp_signals(cp, address, 8, left, right, now_ns=STAMP + 500_000_000)
  report(STAMP + 1, {left: 3, right: 0, low: 0, high: 0})
  assert classic_lighting_state(cp, now_ns=STAMP + 1) == (True, False, False)
  assert not fresh_lamp_signals(cp, address, 8, left, right, now_ns=STAMP + 1)
  cp.dat[address] = bytes(7)
  assert classic_lighting_state(cp, now_ns=STAMP + 1) == (False, False, False)


@pytest.mark.parametrize(("address", "size"), [(0x413, 8), (0x3E3, 16)])
def test_canfd_phase_expires_while_other_frames_remain_fresh(address, size):
  dbc = "hyundai_canfd_generated"
  cp, packer = CANParser(dbc, [(address, 10), (0x175, 50)], 0), CANPacker(dbc)
  bits = ("LEFT_LAMP", "LEFT_LAMP_ALT", "RIGHT_LAMP", "RIGHT_LAMP_ALT")
  assert not fresh_lamp_signals(cp, address, size, *bits, now_ns=STAMP)
  cp.update([(STAMP, [packer.make_can_msg(address, 0, {"LEFT_LAMP_ALT": 1})])])
  assert fresh_lamp_signals(cp, address, size, *bits, now_ns=STAMP)
  cp.update([(STAMP + 500_000_000, [packer.make_can_msg(0x175, 0, {"BrakeLight": 1})])])
  assert not cp.bus_timeout
  assert not fresh_lamp_signals(cp, address, size, *bits, now_ns=STAMP + 500_000_000)
  assert brake_lamp_state(cp, 0x175, 24, "BrakeLight", now_ns=STAMP + 500_000_000) == "on"
