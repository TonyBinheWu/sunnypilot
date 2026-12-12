import pytest

from opendbc.can import CANPacker
from opendbc.car import Bus, structs
from opendbc.car.hyundai.carstate import CarState, EARLY_BSM_PLATFORMS
from opendbc.car.hyundai.rear_gap import REAR_INPUT_MAX_AGE_NS, tbt_bsd_inputs
from opendbc.car.hyundai.values import CAR, DBC


def setup(candidate, enabled=True):
  state = CarState.__new__(CarState)
  state.cp_bsm = None
  config = structs.CarParams(carFingerprint=candidate, enableBsm=enabled)
  parsers = state.get_can_parsers_canfd(config)
  cp, cam = parsers[Bus.pt], parsers[Bus.cam]
  cp.controls_ready = cam.controls_ready = True
  return state, cp, cam, CANPacker(DBC[candidate][Bus.pt])


@pytest.mark.parametrize('platform', sorted(EARLY_BSM_PLATFORMS))
@pytest.mark.parametrize('signal', ['FL_INDICATOR', 'FR_INDICATOR', 'INDICATOR_LEFT_TWO', 'INDICATOR_RIGHT_TWO',
                                    'INDICATOR_LEFT_FOUR', 'INDICATOR_RIGHT_FOUR'])
def test_first_accepted_canfd_bsd_packet_is_not_lost(platform, signal):
  state, cp, cam, packer = setup(platform)
  decoder = cp.message_states[0x1BA]
  assert not decoder.ignore_alive and not decoder.ignore_counter
  now = 5_000_000_000
  ret = structs.CarState()
  packet = packer.make_can_msg('BLINDSPOTS_REAR_CORNERS', cp.bus, {signal: 1})
  assert 0x1BA in cp.update([now, [packet]])
  state._read_canfd_bsm(cp, cam, ret)
  left = signal == 'FL_INDICATOR' or 'LEFT' in signal
  assert (ret.leftBlindspot, ret.rightBlindspot) == (left, not left)
  assert tbt_bsd_inputs(state.cp_bsm, now) == (True, not left)
  assert tbt_bsd_inputs(state.cp_bsm, now + REAR_INPUT_MAX_AGE_NS + 1) == (False, True)
  now += 50_000_000
  cp.update([now, [packer.make_can_msg('BLINDSPOTS_REAR_CORNERS', cp.bus, {})]])
  state._read_canfd_bsm(cp, cam, ret)
  assert not ret.leftBlindspot and not ret.rightBlindspot


def test_no_preselection_without_capability_or_on_another_platform():
  for candidate, enabled in ((CAR.KIA_EV9, False), (CAR.HYUNDAI_IONIQ_5, True)):
    state, cp, cam, _ = setup(candidate, enabled)
    assert 0x1BA not in cp.addresses and 0x1BA not in cam.addresses
    assert state.cp_bsm is None
