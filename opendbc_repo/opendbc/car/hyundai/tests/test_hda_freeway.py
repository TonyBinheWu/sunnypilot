from types import SimpleNamespace

import pytest

from opendbc.can import CANPacker, CANParser
from opendbc.car import structs
from opendbc.car.hyundai import hyundaicanfd
from opendbc.car.hyundai.values import HyundaiFlags

PADDING = [(f, "ff" * 8) for f in (40, 50, 60)]
ORDINARY = [(f, "0000808a32300100") for f in (10, 20, 30)] + PADDING
FREEWAY = [(f, "0000808931300100") for f in (10, 20, 30)] + PADDING
NO_MAP = "0000000800000000"
INVALID = "fffffffbfeff0000"  # recorded in an EV6 in Taiwan


@pytest.fixture
def sent(monkeypatch):
  monkeypatch.setattr(hyundaicanfd, "Params", lambda: SimpleNamespace(get_int=lambda key: 0, get=lambda key: "0"))

  def run(*, on=True, enabled=True, hda=0, corner=2, car=NO_MAP, **out):
    parser = CANParser("hyundai_canfd_generated", [("HDA_INFO_4A3", 0)], 0)
    parser.update([(1, [(0x4A3, bytes.fromhex(car), 0)])])
    state = SimpleNamespace(
      adrv_0x161=None, adrv_0x200=None, adrv_0x1ea=None, ccnc_0x162=None, modelV2=None, scc_control=None, cruise_buttons_msg=None,
      lfahda_cluster={"HDA_CntrlModSta": hda, "HDA_LFA_SymSta": 2}, hda_info_4a3=dict(parser.vl["HDA_INFO_4A3"]) if car else None,
      out=structs.CarState(**{"canValid": True, "gearShifter": "drive", "vEgo": 20., **out}), is_metric=True, paddle_button_prev=0, softHoldActive=0)
    control, packer, road, info = structs.CarControl(enabled=enabled, latActive=enabled), CANPacker("hyundai_canfd_generated"), [], []
    for frame in range(500):
      for address, data, bus in hyundaicanfd.create_ccnc_messages(
          SimpleNamespace(flags=HyundaiFlags.CAMERA_SCC), packer, SimpleNamespace(ECAN=0, CAM=2), frame, control, state, control.hudControl,
          0, False, False, corner, False, 0, 0, hda_freeway=on):
        if address in (0x4A3, 0x4B9):
          assert bus == 2, "only to the ADAS ECU, never to the car"
          (info if address == 0x4A3 else road).append((frame, bytes(data).hex()))
    return road, info
  return run


def test_freeway_only_while_engaged(sent):
  road, info = sent()
  assert road == FREEWAY
  assert info == [(f, "41649a0940000100") for f in range(0, 500, 20)]
  assert sent(car=INVALID)[1] == info
  assert sent(hda=2)[0] == [], "quiet once HDA is offered"
  for released in (dict(enabled=False), dict(brakeHoldActive=True), dict(gearShifter="park"), dict(canValid=False)):
    assert sent(**released) == (ORDINARY, []), released
    assert sent(hda=2, **released)[0] == ORDINARY, "HDA is taken back"


def test_switched_off_nothing_changes(sent):
  assert sent(on=False) == (ORDINARY, [])
  assert sent(on=False, hda=2) == ([], [])
  assert sent(on=False, corner=0) == ([], [])


def test_a_navigation_with_a_map_keeps_its_own_limit(sent):
  parser = CANParser("hyundai_canfd_generated", [("HDA_INFO_4A3", 0)], 0)
  ours = "44509a0900000000"  # class 4 and 80 km/h
  data = sent(car=ours)[1][0][1]
  for payload, link, limit in ((ours, 4, 80), (data, 1, 80)):
    parser.update([(1, [(0x4A3, bytes.fromhex(payload), 0)])])
    assert (parser.vl["HDA_INFO_4A3"]["LinkClass"], parser.vl["HDA_INFO_4A3"]["SPEED_LIMIT"]) == (link, limit)
  assert sent(car="")[1] == [], "a car that never sent 0x4A3 gets none"
