"""The steering wheel button module may pause for a moment, the messages that steer and brake may not."""
from types import SimpleNamespace

import pytest

from opendbc.can import CANPacker
from opendbc.car.hyundai.carstate import CarState
from opendbc.car.hyundai.interface import CarInterface
from opendbc.car.hyundai.values import CAR, DBC, HyundaiFlags
from opendbc.car import Bus

STEP = 10_000_000  # ns


def parser_of(car, alt_buttons=False):
  cp = CarInterface.get_non_essential_params(car)
  cp.flags = int(cp.flags) & ~int(HyundaiFlags.CANFD_ALT_BUTTONS) | (int(HyundaiFlags.CANFD_ALT_BUTTONS) if alt_buttons else 0)
  return CarState.get_can_parsers_canfd(SimpleNamespace(), cp)[Bus.pt], CANPacker(DBC[car][Bus.pt])


def drive(quiet, frames):
  """Two seconds of everything, then `quiet` stops for that many frames. Returns whether CAN stayed valid, and at the end after its return."""
  parser, packer = parser_of(CAR.KIA_EV6)
  names = {"MDPS": 1, "CRUISE_BUTTONS": 2}
  for name in names:
    parser.vl[name]
  valid = []
  for i in range(200 + frames + 50):
    silent = 200 <= i < 200 + frames
    messages = [packer.make_can_msg(name, parser.bus, {})
                for name, every in names.items() if i % every == 0 and not (silent and name == quiet)]
    parser.update([(1_000_000_000 + i * STEP, messages)])
    if i >= 100:
      valid.append(parser.can_valid)
  return all(valid), valid[-1]


@pytest.mark.parametrize("quiet, frames, stays", [
  ("CRUISE_BUTTONS", 41, True),    # as on the road
  ("CRUISE_BUTTONS", 130, False),  # really gone
  ("MDPS", 41, False),             # the steering itself is as strict as before
])
def test_pause(quiet, frames, stays):
  assert drive(quiet, frames) == (stays, True)


def test_cars_with_other_buttons_have_no_such_message():
  parser, _ = parser_of(CAR.KIA_EV6, alt_buttons=True)
  assert 0x1CF not in parser.message_states
