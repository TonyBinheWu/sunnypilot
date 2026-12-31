"""EV6 camera connector can carry either CAN-FD layout. No device parameter writes."""
import time
from types import SimpleNamespace

import pytest

from opendbc.can import CANPacker
from opendbc.car import Bus, gen_empty_fingerprint
from opendbc.car.hyundai import hyundaicanfd, interface
from opendbc.car.hyundai.carstate import CarState
from opendbc.car.hyundai.values import CAR, HyundaiFlags, HyundaiSafetyFlags

ECAN = {0x35: 32, 0x60: 32, 0xA0: 24, 0xEA: 24, 0x125: 16, 0x130: 16, 0x175: 24, 0x1AA: 16, 0x1CF: 8}
CAM = {0x50: 16, 0x2A4: 24}


def camera_fp(offset=0):
  fp = gen_empty_fingerprint()
  fp[offset+1].update(ECAN)
  fp[offset+2].update(CAM)
  return fp


def resolve(monkeypatch, fp, *, car=CAR.KIA_EV6, harness=0, special=0, long=False):
  settings = {'CanfdHDA2': harness, 'HyundaiCameraSCC': special}
  params = SimpleNamespace(get_int=lambda key: settings.get(key, 0), get_bool=lambda key: False)
  for module in (interface, hyundaicanfd):
    monkeypatch.setattr(module, 'Params', lambda: params)
  return interface.CarInterface.get_params(car, fp, [], long, False, False)


@pytest.mark.parametrize('long', (False, True))
@pytest.mark.parametrize('offset', (0, 4))
def test_camera_matches_existing_automatic_configuration(monkeypatch, long, offset):
  fp = camera_fp(offset)
  fp[offset].update(CAM)  # Camera traffic may also appear on the other side at startup.
  cp = resolve(monkeypatch, fp, long=long)
  assert cp.flags & HyundaiFlags.CANFD_HDA2
  assert not cp.flags & (HyundaiFlags.CANFD_HDA2_ALT_STEERING | HyundaiFlags.CANFD_ALT_BUTTONS | HyundaiFlags.ANGLE_CONTROL)
  assert cp.safetyConfigs[-1].safetyParam & HyundaiSafetyFlags.CANFD_LKA_STEERING
  buses = hyundaicanfd.CanBus(cp)
  assert (buses.ECAN, buses.ACAN, buses.CAM) == (offset+1, offset, offset+2)
  parsers = CarState.get_can_parsers_canfd(SimpleNamespace(), cp)
  assert parsers[Bus.pt].bus == offset+1 and parsers[Bus.cam].bus == offset+2
  assert 0x1CF in parsers[Bus.pt].addresses
  auto = resolve(monkeypatch, fp, harness=2, long=long)
  assert cp.to_dict() == auto.to_dict()


@pytest.mark.parametrize('bus,addr', [(1, a) for a in ECAN] + [(2, a) for a in CAM])
@pytest.mark.parametrize('length', [None, 7])
def test_missing_or_wrong_dlc_keeps_camera_default(monkeypatch, bus, addr, length):
  fp = camera_fp()
  if length is None:
    del fp[bus][addr]
  else:
    fp[bus][addr] = length
  cp = resolve(monkeypatch, fp)
  assert not cp.flags & HyundaiFlags.CANFD_HDA2
  assert not cp.safetyConfigs[-1].safetyParam & HyundaiSafetyFlags.CANFD_LKA_STEERING
  assert hyundaicanfd.CanBus(cp).ECAN == 0


@pytest.mark.parametrize('bus,addr,dlc', [(0, 0xA0, 24), (2, 0x125, 16), (2, 0x110, 32), (2, 0xCB, 24),
                                         (1, 0x105, 32), (1, 0x50, 16), (1, 0x40, 8)])
def test_ambiguous_camera_or_drivetrain(monkeypatch, bus, addr, dlc):
  fp = camera_fp()
  fp[bus][addr] = dlc
  assert not resolve(monkeypatch, fp).flags & HyundaiFlags.CANFD_HDA2


def test_loss_of_required_buttons_still_invalidates_without_live_bus_switch(monkeypatch):
  cp = resolve(monkeypatch, camera_fp())
  parser = CarState.get_can_parsers_canfd(SimpleNamespace(), cp)[Bus.pt]
  packer = CANPacker('hyundai_canfd_generated')
  start = time.monotonic_ns()
  for tick in range(80):  # the buttons may be silent for 1 s
    # Keep the correct bus alive. A required message moving to another bus
    # after startup must still trip the original CAN watchdog.
    bus = 1 if tick < 15 else 0
    packets = [packer.make_can_msg('CRUISE_BUTTONS', bus, {}), packer.make_can_msg('WHEEL_SPEEDS', 1, {})]
    parser.update([(start + tick * 20_000_000, packets)])
    valid = parser.can_valid
    if tick == 14:
      assert valid
  assert not valid and not parser.bus_timeout
  assert parser.bus == 1


def test_conventional_camera_and_explicit_ecu(monkeypatch):
  fp = camera_fp()
  fp[0], fp[1] = fp[1], fp[0]
  assert hyundaicanfd.CanBus(resolve(monkeypatch, fp)).ECAN == 0
  assert not resolve(monkeypatch, camera_fp(), special=1).flags & HyundaiFlags.CANFD_HDA2
  assert resolve(monkeypatch, gen_empty_fingerprint(), harness=1).flags & HyundaiFlags.CANFD_HDA2


@pytest.mark.parametrize('car', [CAR.KIA_EV6_PE, CAR.KIA_EV9, CAR.KIA_SORENTO_2024, CAR.HYUNDAI_IONIQ_5])
def test_other_platforms_unchanged(monkeypatch, car):
  assert not resolve(monkeypatch, camera_fp(), car=car).flags & HyundaiFlags.CANFD_HDA2
