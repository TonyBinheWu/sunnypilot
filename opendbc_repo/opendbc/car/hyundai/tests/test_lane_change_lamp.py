from types import SimpleNamespace as NS

import pytest

from opendbc.can import CANPacker, CANParser
from opendbc.car import structs
from opendbc.car.hyundai import hyundaicanfd as fd
from opendbc.car.hyundai.values import CAR, HyundaiFlags

SECOND = 1_000_000_000


def drive(speed=25., left=True, right=False, state=None, **out):
  meta = NS(laneChangeState=fd.LaneChangeState.off if state is None else state, laneChangeAvailableLeft=left, laneChangeAvailableRight=right)
  out = {**dict(vEgo=speed, canValid=True, canTimeout=False, gearShifter='drive', steerFaultTemporary=False, steerFaultPermanent=False), **out}
  return NS(out=NS(**out), modelV2=NS(timestampEof=0, meta=meta), trailer_connected=False)


def run(lamp, car, start, seconds, active=True, stale=False):
  result, now = 0, start
  while now <= start + seconds * SECOND:
    car.modelV2.timestampEof = now - (SECOND if stale else 50_000_000)
    result = lamp.update(car, NS(latActive=active), now)
    now += 50_000_000
  return result


def test_green_only_when_a_lane_change_is_possible():
  for car, options, expected in (
    (drive(), {}, 2), (drive(left=False, right=True), {}, 2), (drive(left=False), {}, 1), (drive(speed=8.), {}, 1),
    (drive(), {'stale': True}, 1), (drive(), {'active': False}, 0), (drive(canValid=False), {}, 0), (drive(gearShifter='reverse'), {}, 0),
    (drive(steerFaultTemporary=True), {}, 0), (drive(left=False, state=fd.LaneChangeState.laneChangeStarting), {}, 2)):
    assert run(fd.LaneChangeLamp(), car, SECOND, 3, **options) == expected
  trailer = drive()
  trailer.trailer_connected = True
  assert run(fd.LaneChangeLamp(), trailer, SECOND, 3) == 1


def test_short_changes_do_not_flicker_but_disengaging_is_immediate():
  lamp = fd.LaneChangeLamp()
  assert run(lamp, drive(), SECOND, .4) == 1
  assert run(lamp, drive(), 2 * SECOND, 1) == 2
  assert run(lamp, drive(left=False), 4 * SECOND, 1.2) == 2
  assert run(lamp, drive(left=False), 6 * SECOND, 2) == 1
  assert run(lamp, drive(), 9 * SECOND, 1) == 2
  assert run(lamp, drive(), 11 * SECOND, 0, active=False) == 0


@pytest.mark.parametrize('camera', [True, False])
@pytest.mark.parametrize('stock,message,assist,expected', [(0, 0, 2, 2), (0, 0, 1, 1), (0, 0, 0, 0), (1, 0, 2, 1), (2, 0, 1, 2), (4, 0, 2, 4), (5, 0, 2, 5), (0, 3, 2, 0)])
def test_the_states_of_the_ecu_have_priority(camera, stock, message, assist, expected):
  packer = CANPacker('hyundai_canfd_generated')
  source, shown = (CANParser('hyundai_canfd_generated', [('ADRV_0x1ea', 0)], bus) for bus in (2, 0))
  now = 10 * SECOND
  source.update([now, [packer.make_can_msg('ADRV_0x1ea', 2, {'SET_ME_FF': 255, 'HDA_MODE2': stock, 'AUTOLANECHANGE_MSG': message, 'LANELINE_CURVATURE': 3})]])
  frame, = fd._ev6_three_lane_message(packer, 0, source, now, None, camera=camera, assist=assist)
  shown.update([now, [frame]])
  assert shown.vl['ADRV_0x1ea']['HDA_MODE2'] == expected
  assert shown.vl['ADRV_0x1ea']['LANELINE_CURVATURE'] == 3 and shown.vl['ADRV_0x1ea']['SET_ME_FF'] == 255


class Messages(dict):
  def __init__(self, now, **nav):
    super().__init__(carrotMan=NS(**{**dict(activeCarrot=0, nRoadLimitSpeed=0), **nav}))
    self.valid = self.alive = {'carrotMan': True}
    self.logMonoTime = {'carrotMan': now}


def test_nav_is_ready_with_a_route_or_a_limit_and_green_while_it_holds_the_speed():
  from opendbc.car.hyundai.cluster_indicators import NavLamp
  now, on = 10 * SECOND, NS(enabled=True, longActive=True)
  assert NavLamp().update(Messages(now), on, now, False) == 0
  assert NavLamp().update(Messages(now, activeCarrot=2), on, now, False) == 1
  assert NavLamp().update(Messages(now, nRoadLimitSpeed=110), on, now, False) == 1
  assert NavLamp().update(Messages(now - 3 * SECOND, nRoadLimitSpeed=110), on, now, False) == 0
  lamp, sm = NavLamp(), Messages(now, nRoadLimitSpeed=110)
  assert lamp.update(sm, on, now, True) == 2
  assert lamp.update(sm, on, now + SECOND, False) == 2 and lamp.update(sm, on, now + 2 * SECOND - 1, False) == 1
  assert lamp.update(sm, NS(enabled=True, longActive=False), now, True) == 0


@pytest.mark.parametrize('oper,onoff,mode,lamp,expected', [(0, 2, 1, 2, 2), (0, 1, 1, 1, 1), (0, 2, 0, 2, 0), (1, 2, 1, 2, 1), (3, 2, 1, 2, 3), (0, 2, 1, 0, 0), (0, 2, 2, 1, 1)])
@pytest.mark.parametrize('seen', [True, False])
def test_nav_only_fills_the_dark_lamp_of_the_ecu(oper, onoff, mode, lamp, expected, seen):
  values = dict(ACCMode=mode)
  stock = dict(NSCCOper=oper, NSCCOnOff=onoff) if seen else {}
  fd._copy_ev6_scc_display(values, stock)
  silent = NS(ts_nanos={}, vl={})
  fd._show_nav_lamp(values, stock, silent, 10 * SECOND, lamp)
  assert values['NSCCOper'] == (expected if seen else lamp if mode else 0)


def decoded(messages, name):
  address = fd_address(name)
  parser = CANParser('hyundai_canfd_generated', [(name, 0)], 0)
  parser.update([SECOND, [m for m in messages if m[0] == address]])
  return parser.vl[name]


def fd_address(name):
  return CANPacker('hyundai_canfd_generated').dbc.name_to_msg[name].address


@pytest.mark.parametrize('car', [CAR.KIA_EV9, CAR.KIA_SPORTAGE_5TH_GEN, CAR.HYUNDAI_SANTAFE_MX5, CAR.KIA_SORENTO_2024])
@pytest.mark.parametrize('stock,message,assist,expected', [(0, 0, 2, 2), (0, 0, 1, 1), (0, 0, 0, 0), (1, 0, 2, 1), (5, 0, 2, 5), (0, 3, 2, 0)])
def test_the_lane_change_lamp_of_other_camera_cars(monkeypatch, car, stock, message, assist, expected):
  monkeypatch.setattr(fd, 'Params', lambda: NS(get_int=lambda key: 0, get=lambda key: '0'))
  packer, camera, now = CANPacker('hyundai_canfd_generated'), CANParser('hyundai_canfd_generated', [('ADRV_0x1ea', 0)], 2), 10 * SECOND
  camera.update([now, [packer.make_can_msg('ADRV_0x1ea', 2, {'HDA_MODE2': stock, 'AUTOLANECHANGE_MSG': message})]])
  cs = NS(adrv_0x161=None, adrv_0x200=None, ccnc_0x162=None, adrv_0x1ea=dict(camera.vl['ADRV_0x1ea']), cp_cam=camera, modelV2=None,
          lfahda_cluster=None, cruise_buttons_msg=None, is_metric=True, paddle_button_prev=0, softHoldActive=0, trailer_connected=False,
          out=structs.CarState(canValid=True), radarState=None)
  cc = structs.CarControl()
  flags = HyundaiFlags.CAMERA_SCC | HyundaiFlags.CANFD
  messages = fd.create_ccnc_messages(NS(flags=flags, carFingerprint=car, openpilotLongitudinalControl=True), packer, NS(ECAN=0, CAM=2), 5, cc, cs,
                                     cc.hudControl, 0, False, False, 0, False, 0, 0, now_nanos=now, assist=assist)
  assert decoded(messages, 'ADRV_0x1ea')['HDA_MODE2'] == expected
  assert cs.adrv_0x1ea['HDA_MODE2'] == stock  # the received state decides about the main button


@pytest.mark.parametrize('assist,expected', [(0, 1), (1, 1), (2, 2)])
def test_the_lane_change_lamp_beside_a_silent_ecu(assist, expected):
  cp = NS(flags=HyundaiFlags.CANFD_HDA2, carFingerprint=CAR.KIA_EV9, openpilotLongitudinalControl=True)
  messages = fd.create_adrv_messages(cp, CANPacker('hyundai_canfd_generated'), NS(ECAN=0), 5, assist=assist)
  assert decoded(messages, 'ADRV_0x1ea')['HDA_MODE2'] == expected


def cruise(oper=0, onoff=2, **out):
  return NS(scc_control={'COUNTER': 1, 'NSCCOper': oper, 'NSCCOnOff': onoff, 'InfoDisplay': 0}, softHoldActive=0, paddle_button_prev=0,
            out=NS(**{**dict(aEgo=0., vEgo=15., brakeHoldActive=False, parkingBrake=False, canValid=True, cruiseState=NS(available=True, standstill=False)), **out}))


@pytest.mark.parametrize('oper,onoff,lamp,valid,expected', [(0, 2, 2, True, 2), (0, 2, 1, True, 1), (0, 2, 0, True, 0), (1, 2, 2, True, 1),
                                                            (3, 2, 2, True, 3), (0, 3, 2, True, 0), (0, 2, 2, False, 0)])
def test_nav_of_other_camera_cars(oper, onoff, lamp, valid, expected):
  frames = [fd.create_acc_control_scc2(CANPacker('hyundai_canfd_generated'), NS(ECAN=0), True, 0., -.2, False, False, 80., NS(leadDistanceBars=2),
                                       NS(carrot_cruise=0, jerk_u=1., jerk_l=2.), cruise(oper, onoff, canValid=valid), nav_lamp=x)[0] for x in (lamp, 0)]
  shown, plain = (dict(decoded([frame], 'SCC_CONTROL')) for frame in frames)
  assert shown['NSCCOper'] == expected
  assert {k for k in shown if shown[k] != plain[k]} <= {'NSCCOper', 'NSCCOnOff', 'CHECKSUM'}  # speed control is untouched


@pytest.mark.parametrize('ecu_reports', [True, False])
def test_nav_without_camera_waits_for_a_silent_ecu(ecu_reports):
  packer, now = CANPacker('hyundai_canfd_generated'), 10 * SECOND
  car = cruise()
  car.cp = CANParser('hyundai_canfd_generated', [('SCC_CONTROL', 0)], 0)
  if ecu_reports:
    car.cp.update([now, [packer.make_can_msg('SCC_CONTROL', 0, {})]])
  frame, _ = fd.create_acc_control(packer, NS(ECAN=0), True, 0., -.2, False, False, 80., NS(leadDistanceBars=2), 1., 2., car, now_nanos=now, nav_lamp=2)
  assert decoded([frame], 'SCC_CONTROL')['NSCCOper'] == (0 if ecu_reports else 2)


@pytest.mark.parametrize('car,flags', [(CAR.KIA_EV9, HyundaiFlags.CANFD_HDA2), (CAR.KIA_EV9, 0), (CAR.KIA_SORENTO_2024, 0),
                                       (CAR.HYUNDAI_SANTAFE_MX5, 0), (CAR.KIA_SPORTAGE_5TH_GEN, 0)])
@pytest.mark.parametrize('stock,lamp,route,expected', [(0, 0, 0, 0), (0, 1, 0, 1), (0, 2, 0, 2), (4, 1, 0, None)])
def test_the_nav_letters_of_the_ccnc_clusters(monkeypatch, car, flags, stock, lamp, route, expected):
  """A speed limit alone lights them, as on the clusters that listen to SCC_CONTROL."""
  monkeypatch.setattr(fd, 'Params', lambda: NS(get_int=lambda key: 0, get=lambda key: '0'))
  packer, camera, now = CANPacker('hyundai_canfd_generated'), CANParser('hyundai_canfd_generated', [('ADRV_0x161', 0)], 2), 10 * SECOND
  camera.update([now, [packer.make_can_msg('ADRV_0x161', 2, {'NAV_ICON': stock})]])
  cs = NS(adrv_0x161=dict(camera.vl['ADRV_0x161']), adrv_0x200=None, ccnc_0x162=None, adrv_0x1ea=None, cp_cam=camera, modelV2=None, cp_bsm=None,
          lfahda_cluster=None, cruise_buttons_msg=None, is_metric=True, paddle_button_prev=0, softHoldActive=0, trailer_connected=False,
          out=structs.CarState(canValid=True), radarState=None)
  cc = structs.CarControl(enabled=True, longActive=True)
  cp = NS(flags=HyundaiFlags.CAMERA_SCC | HyundaiFlags.CANFD | flags, carFingerprint=car, openpilotLongitudinalControl=True)
  shown, plain = (decoded(fd.create_ccnc_messages(cp, packer, NS(ECAN=0, CAM=2), 5, cc, cs, cc.hudControl, 0, False, False, 0, False, 0, 0,
                                                  now_nanos=now, nav_lamp=x), 'ADRV_0x161') for x in (lamp, 0))
  if expected is not None:
    assert shown['NAV_ICON'] == expected
  assert shown['NAV_ICON'] >= plain['NAV_ICON']
  assert {k for k in shown if shown[k] != plain[k]} <= {'NAV_ICON', 'CHECKSUM', 'COUNTER'}


@pytest.mark.parametrize('v_cruise,enabled,shown', [(255., False, 0), (80., False, 1), (80., True, 3), (255., True, 3)])
def test_no_set_speed_before_the_driver_has_set_one(monkeypatch, v_cruise, enabled, shown):
  monkeypatch.setattr(fd, 'Params', lambda: NS(get=lambda key: '0'))
  out = structs.CarState(canValid=True, vCruise=v_cruise)
  out.cruiseState.available = True
  values = fd._cluster_cruise_display(NS(out=out, is_metric=True), structs.CarControl(enabled=enabled), structs.CarControl().hudControl, None)
  assert values['SETSPEED'] == values['SETSPEED_HUD'] == shown and values['HDA_ICON'] == (2 if enabled else 1)


@pytest.mark.parametrize('frame_1ea', [False, True])
@pytest.mark.parametrize('stock,assist,blind,expected', [(0, 0, False, (0, 0)), (0, 1, False, (1, 1)), (0, 2, False, (2, 2)), (0, 2, True, (1, 2)), (4, 2, False, (4, 2))])
def test_the_lane_change_icons_of_a_sorento_without_the_three_lane_frame(monkeypatch, frame_1ea, stock, assist, blind, expected):
  monkeypatch.setattr(fd, 'Params', lambda: NS(get_int=lambda key: 0, get=lambda key: '0'))
  packer, camera, now = CANPacker('hyundai_canfd_generated'), CANParser('hyundai_canfd_generated', [('ADRV_0x161', 0), ('ADRV_0x1ea', 0)], 2), 10 * SECOND
  camera.update([now, [packer.make_can_msg('ADRV_0x161', 2, {'LCA_LEFT_ICON': stock}), packer.make_can_msg('ADRV_0x1ea', 2, {})]])
  cs = NS(adrv_0x161=dict(camera.vl['ADRV_0x161']), adrv_0x200=None, ccnc_0x162=None, adrv_0x1ea=dict(camera.vl['ADRV_0x1ea']) if frame_1ea else None,
          cp_cam=camera, modelV2=None, cp_bsm=None, lfahda_cluster=None, cruise_buttons_msg=None, is_metric=True, paddle_button_prev=0, softHoldActive=0,
          trailer_connected=False, out=structs.CarState(canValid=True, leftBlindspot=blind), radarState=None)
  cc = structs.CarControl(enabled=True, latActive=True, longActive=True)
  cp = NS(flags=HyundaiFlags.CAMERA_SCC | HyundaiFlags.CANFD, carFingerprint=CAR.KIA_SORENTO_2024, openpilotLongitudinalControl=True)
  shown = decoded(fd.create_ccnc_messages(cp, packer, NS(ECAN=0, CAM=2), 5, cc, cs, cc.hudControl, 0, False, False, 0, False, 0, 0,
                                          now_nanos=now, assist=assist), 'ADRV_0x161')
  assert (shown['LCA_LEFT_ICON'], shown['LCA_RIGHT_ICON']) == ((stock, 0) if frame_1ea else expected)
