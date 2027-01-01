import copy
import math
import numpy as np
from opendbc.car.hyundai.scalar import clip_float
from opendbc.car import CanBusBase, DT_CTRL
from opendbc.car.carlog import carlog
from opendbc.car.crc import CRC16_XMODEM
from opendbc.car.hyundai.values import CAR, HyundaiFlags, HyundaiExtFlags, has_hda2_cluster, kia_hda2
from opendbc.car.hyundai.stopping import MOVING_SPEED, STOP_LOWER_BAND
from opendbc.car.hyundai.stop_object import apply_signal_stop_object
from opendbc.car.hyundai.cluster_radar import healthy_radar
from opendbc.car.hyundai.rear_gap import oem_bsd_indicator
from openpilot.common.params import Params
from openpilot.common.filter_simple import FirstOrderFilter
from opendbc.car.common.conversions import Conversions as CV
from openpilot.cereal import log

LaneChangeState = log.LaneChangeState
LaneChangeDirection = log.LaneChangeDirection
TurnDirection = log.Desire

ACC_CONTROL_DT = 1.0 / 50.0


def longitudinal_interlock_active(CS) -> bool:
  return CS.out.brakeHoldActive or CS.out.parkingBrake


def apply_accel_jerk_limit(a_raw: float, a_value_last: float, jerk_u: float, jerk_l: float,
                           dt: float = ACC_CONTROL_DT) -> float:
  """Ramp aReqValue toward aReqRaw using the asymmetric stock SCC jerk limits."""
  upper_step = max(0.0, float(jerk_u)) * dt
  lower_step = max(0.0, float(jerk_l)) * dt
  return clip_float(a_raw, a_value_last - lower_step, a_value_last + upper_step)


def apply_canfd_stopping(values, CS, controller, accel, previous_value, jerk_u, jerk_l):
  """Apply the zero-aReq stopping sequence after the normal SCC interlocks."""
  if controller is None:
    return

  wheels = CS.out.wheelSpeeds
  speeds = [CS.out.vEgo, CS.out.vEgoRaw, wheels.fl, wheels.fr, wheels.rl, wheels.rr]
  finite = all(math.isfinite(v) for v in (*speeds, CS.out.aEgo, accel, values["aReqValue"], previous_value, jerk_u, jerk_l))
  speed = max(abs(v) for v in speeds) if finite else 0.0
  soft_hold = CS.softHoldActive > 0 and CS.out.cruiseState.available
  # Only an armed, stationary soft hold may remain active while the driver brakes.
  # Ordinary braking and pedal input while moving keep their existing interlock.
  brake_blocked = CS.out.brakePressed and not (soft_hold and speed <= MOVING_SPEED)
  blocked = (not finite or not CS.out.canValid or brake_blocked or CS.out.gasPressed
             or str(CS.out.gearShifter) != "drive" or longitudinal_interlock_active(CS))
  previous_phase = controller.phase
  command = controller.update(
    active=values["ACCMode"] == 1 and not blocked, requested=bool(values["StopReq"]), speed=speed,
    held=CS.canfdSccHoldActive, accel=accel, previous_value=previous_value,
    jerk_u=max(0.0, min(jerk_u, 5.0)), jerk_l=max(1.0, min(jerk_l, 5.0)),
  )
  if blocked or values["ACCMode"] != 1:
    values.update(StopReq=0, aReqRaw=0.0, aReqValue=0.0, AccelLimitBandLower=0.0)
    if not finite:
      values.update(ACCMode=0, JerkUpperLimit=1.0, JerkLowerLimit=1.0)
  elif command is not None:
    values.update(StopReq=command.stop_req, aReqRaw=command.raw, aReqValue=command.value,
                  AccelLimitBandUpper=0.0, AccelLimitBandLower=command.lower)
  else:
    # Establish the fixed band during ordinary active ACC, before any stop
    # request. Approach/held packets retain it instead of adding a band edge
    # alongside StopReq. This is a timing trial, not an OEM hold guarantee.
    values["AccelLimitBandLower"] = STOP_LOWER_BAND

  # Apply only to the final packet, after approach and interlocks select StopReq.
  # The first StopReq frame already carries zero Raw/Value; Upper may rise next.
  values["JerkUpperLimit"] = controller.limit_scc_jerk_upper(values["StopReq"], values["JerkUpperLimit"])

  if controller.phase != previous_phase:
    carlog.warning({"event": "carrot_stopping", "from": str(previous_phase), "phase": str(controller.phase),
                    "reason": controller.reason, "speed": speed, "aEgo": CS.out.aEgo,
                    "held": CS.canfdSccHoldActive,
                    "soft_hold": soft_hold,
                    "StopReq": values["StopReq"], "aReqRaw": values["aReqRaw"], "aReqValue": values["aReqValue"]})


def hyundai_crc8(data: bytes) -> int:
  poly = 0x2F
  crc = 0xFF

  for byte in data:
    crc ^= byte
    for _ in range(8):
      if crc & 0x80:
        crc = ((crc << 1) ^ poly) & 0xFF
      else:
        crc = (crc << 1) & 0xFF

  return crc ^ 0xFF

class CanBus(CanBusBase):
  def __init__(self, CP, fingerprint=None, lka_steering=None) -> None:
    super().__init__(CP, fingerprint)

    if lka_steering is None:
      lka_steering = CP.flags & HyundaiFlags.CANFD_HDA2 if CP is not None else False

    # On the CAN-FD platforms, the LKAS camera is on both A-CAN and E-CAN. LKA steering cars
    # have a different harness than the LFA steering variants in order to split
    # a different bus, since the steering is done by different ECUs.
    self._a, self._e = 1, 0
    if lka_steering and Params().get_int("HyundaiCameraSCC") == 0:  #배선개조는 무조건 Bus0가 ECAN임.
      self._a, self._e = 0, 1

    self._a += self.offset
    self._e += self.offset
    self._cam = 2 + self.offset

  @property
  def ECAN(self):
    return self._e

  @property
  def ACAN(self):
    return self._a

  @property
  def CAM(self):
    return self._cam

# CAN LIST (CAM)  - 롱컨개조시... ADAS + CAM
# 160: ADRV_0x160
# 1da: ADRV_0x1da
# 1ea: ADRV_0x1ea
# 200: ADRV_0x200
# 345: ADRV_0x345
# 1fa: CLUSTER_SPEED_LIMIT
# 12a: LFA
# 1e0: LFAHDA_CLUSTER
# 11a:
# 1b5:
# 1a0: SCC_CONTROL

# CAN LIST (ACAN)
# 160: ADRV_0x160
# 51: ADRV_0x51
# 180: CAM_0x180
# ...
# 185: CAM_0x185
# 1b6: CAM_0x1b6
# ...
# 1b9: CAM_0x1b9
# 1fb: CAM_0x1fb
# 2a2 - 2a4
# 2bb - 2be
# LKAS
# 201 - 2a0



def create_steering_messages_camera_scc(frame, packer, CP, CAN, CC, lat_active, apply_steer, CS, apply_angle, max_torque, angle_control, *, send_torque=True):

  emergency_steering = False
  if CS.adrv_0x161 is not None:
    values = CS.adrv_0x161
    emergency_steering = values["ALERTS_1"] in [11, 12, 13, 14, 15, 21, 22, 23, 24, 25, 26]


  ret = []
  if CS.mdps is not None:
    values = copy.copy(CS.mdps)
    # Seed once from RX; subsequent counters follow actual transmissions, not RX timing.
    rx_counter = values.pop("COUNTER", None)
    if angle_control:
      if CS.lfa_alt is not None:
        values["LFA2_ACTIVE"] = CS.lfa_alt["LKAS_ANGLE_ACTIVE"]
    else:
      if CS.lfa is not None:
        values["LKA_ACTIVE"] = 1 if CS.lfa["STEER_REQ"] == 1 else 0

    if frame % 1000 < 40:
      values["STEERING_COL_TORQUE"] += 220
    ret.append(packer.make_can_msg("MDPS", CAN.CAM, values, rx_counter=rx_counter))

  if frame % 10 == 0:
    if CS.steer_touch_2af is not None:
      values = copy.copy(CS.steer_touch_2af)
      if frame % 1000 < 40:
        values["TOUCH_DETECT"] = 3
        values["TOUCH1"] = 50
        values["TOUCH2"] = 50
        values["CHECKSUM_"] = 0
        dat = packer.make_can_msg("STEER_TOUCH_2AF", 0, values)[1]
        values["CHECKSUM_"] = hyundai_crc8(dat[1:8])

      ret.append(packer.make_can_msg("STEER_TOUCH_2AF", CAN.CAM, values))

  if angle_control:
    if CS.lfa_alt is not None:
      values = copy.copy(CS.lfa_alt)
      rx_counter = values.pop("COUNTER", None)
      if emergency_steering:
        pass
      else:
        #values = {} #CS.lfa_alt
        values["LKAS_ANGLE_ACTIVE"] = 2 if CC.latActive else 1
        values["LKAS_ANGLE_CMD"] = -apply_angle
        values["LKAS_ANGLE_MAX_TORQUE"] = max_torque if CC.latActive else 0
      ret.append(packer.make_can_msg("LFA_ALT", CAN.ECAN, values, rx_counter = rx_counter))

    if CS.lfa is not None:
      values = copy.copy(CS.lfa)
      rx_counter = values.pop("COUNTER", None)
      if not emergency_steering:
        values["LKA_MODE"] = 0
        values["LKA_ICON"] = 2 if CC.latActive else 1
        values["TORQUE_REQUEST"] = -1024  # apply_steer,
        values["VALUE63"] = 0 # LKA_ASSIST
        values["STEER_REQ"] = 0  # 1 if lat_active else 0,
        values["HAS_LANE_SAFETY"] = 0  # hide LKAS settings
        values["LKA_ACTIVE"] = 3 if CC.latActive else 0  # this changes sometimes, 3 seems to indicate engaged
        values["VALUE64"] = 0  #STEER_MODE, NEW_SIGNAL_2
        values["LKAS_ANGLE_CMD"] = -25.6 #-apply_angle,
        values["LKAS_ANGLE_ACTIVE"] = 0 #2 if lat_active else 1,
        values["LKAS_ANGLE_MAX_TORQUE"] = 0 #max_torque if lat_active else 0,
        values["NEW_SIGNAL_1"] = 10
      ret.append(packer.make_can_msg("LFA", CAN.ECAN, values, rx_counter = rx_counter))

  elif send_torque and CS.lfa is not None:
    values = {}
    values["LKA_MODE"] = 2
    values["LKA_ICON"] = 2 if lat_active else 1
    values["TORQUE_REQUEST"] = apply_steer
    values["STEER_REQ"] = 1 if lat_active else 0
    values["VALUE64"] = 0  # STEER_MODE, NEW_SIGNAL_2
    values["HAS_LANE_SAFETY"] = 0
    values["LKA_ACTIVE"] = 0 # NEW_SIGNAL_1

    # The ccNC Sorento uses the same MDPS damping with and without a torque request.
    values["DampingGain"] = 0 if lat_active and CP.carFingerprint != CAR.KIA_SORENTO_2024 else 100
    #values["VALUE63"] = 0

    #values["VALUE82_SET256"] = 0

    ret.append(packer.make_can_msg("LFA", CAN.ECAN, values))

  return ret

def create_steering_messages(packer, CP, CAN, enabled, lat_active, apply_steer, apply_angle, max_torque, angle_control):

  ret = []
  if angle_control:
    # With stock SCC the ADAS ECU owns the cluster bus. Only update the icon
    # already carried in LKAS_ALT, never transmit a second set of cluster frames.
    ev9_stock_adas = (getattr(CP, "carFingerprint", None) == CAR.KIA_EV9
                      and CP.flags & HyundaiFlags.CANFD_HDA2 and CP.flags & HyundaiFlags.CANFD_HDA2_ALT_STEERING
                      and not CP.openpilotLongitudinalControl and not CP.flags & HyundaiFlags.CAMERA_SCC)
    icon_active = lat_active if ev9_camera_cluster(CP) or ev9_stock_adas else enabled
    values = {
      "LKA_MODE": 0,
      "LKA_ICON": 2 if icon_active else 1,
      "TORQUE_REQUEST": 0,  # apply_steer,
      "VALUE63": 0, # LKA_ASSIST
      "STEER_REQ": 0,  # 1 if lat_active else 0,
      "HAS_LANE_SAFETY": 0,  # hide LKAS settings
      "LKA_ACTIVE": 3 if lat_active else 0,  # this changes sometimes, 3 seems to indicate engaged
      "VALUE64": 0,  #STEER_MODE, NEW_SIGNAL_2
      "LKAS_ANGLE_CMD": -apply_angle,
      "LKAS_ANGLE_ACTIVE": 2 if lat_active else 1,
      "LKAS_ANGLE_MAX_TORQUE": max_torque if lat_active else 0,

      # test for EV6PE
      "NEW_SIGNAL_1": 10, #2,
      "DampingGain": 9,
      "VALUE231": 146,
      "VALUE239": 1,
      "VALUE247": 255,
      "VALUE255": 255,
    }
  else:
    values = {
      "LKA_MODE": 2,
      "LKA_ICON": 2 if enabled else 1,
      "TORQUE_REQUEST": apply_steer,
      "DampingGain": 100, #3 if enabled else 100,
      "STEER_REQ": 1 if lat_active else 0,
      #"STEER_MODE": 0,
      "HAS_LANE_SAFETY": 0,  # hide LKAS settings
      "VALUE63": 0,
      "VALUE64": 100,
    }

  if CP.flags & HyundaiFlags.CANFD_HDA2:
    lkas_msg = "LKAS_ALT" if CP.flags & HyundaiFlags.CANFD_HDA2_ALT_STEERING else "LKAS"
    if CP.openpilotLongitudinalControl:
      ret.append(packer.make_can_msg("LFA", CAN.ECAN, values))
    if not (CP.flags & HyundaiFlags.CAMERA_SCC):
      ret.append(packer.make_can_msg(lkas_msg, CAN.ACAN, values))
  else:
    ret.append(packer.make_can_msg("LFA", CAN.ECAN, values))

  return ret

def create_suppress_lfa(packer, CAN, CS):
  if CS.cam_0x362 is not None:
    suppress_msg = "CAM_0x362"
    lfa_block_msg = CS.cam_0x362
  elif CS.cam_0x2a4 is not None:
    suppress_msg = "CAM_0x2a4"
    lfa_block_msg = CS.cam_0x2a4
  else:
    return []

  #values = {f"BYTE{i}": lfa_block_msg[f"BYTE{i}"] for i in range(3, msg_bytes) if i != 7}
  values = copy.copy(lfa_block_msg)
  values["COUNTER"] = lfa_block_msg["COUNTER"]
  values["SET_ME_0"] = 0
  values["SET_ME_0_2"] = 0
  values["LEFT_LANE_LINE"] = 0
  values["RIGHT_LANE_LINE"] = 0
  return [packer.make_can_msg(suppress_msg, CAN.ACAN, values)]

def create_buttons(packer, CP, CAN, cnt, btn):
  values = {
    "COUNTER": cnt,
    "SET_ME_1": 1,
    "CRUISE_BUTTONS": btn,
  }

  #bus = CAN.ECAN if CP.flags & HyundaiFlags.CANFD_HDA2 else CAN.CAM
  bus = CAN.ECAN
  return packer.make_can_msg("CRUISE_BUTTONS", bus, values)

def create_acc_cancel(packer, CP, CAN, cruise_info_copy):
  # TODO: why do we copy different values here?
  if CP.flags & HyundaiFlags.CANFD_CAMERA_SCC:
    values = {s: cruise_info_copy[s] for s in [
      "COUNTER",
      "CHECKSUM",
      "NEW_SIGNAL_1",
      "MainMode_ACC",
      "ACCMode",
      "ZEROS_9",
      "CRUISE_STANDSTILL",
      "ZEROS_5",
      "DISTANCE_SETTING",
      "VSetDis",
    ]}
  else:
    values = {s: cruise_info_copy[s] for s in [
      "COUNTER",
      "CHECKSUM",
      "ACCMode",
      "VSetDis",
      "CRUISE_STANDSTILL",
    ]}
  values.update({
    "ACCMode": 4,
    "aReqRaw": 0.0,
    "aReqValue": 0.0,
  })
  return packer.make_can_msg("SCC_CONTROL", CAN.ECAN, values)

def create_lfahda_cluster(packer, CS, CAN, long_active, lat_active, *, suppress_camera_auto_disengage=False, dm_alert=0):


  if CS.lfahda_cluster is not None:
    values = copy.copy(CS.lfahda_cluster)
    rx_counter = values.pop("COUNTER", None)
  else:
    return []
    values = {}
    rx_counter = None
    values["LFA_OptUsmSta"] = 2
    values["HDA_OptUsmSta"] = 2
  values["HDA_CntrlModSta"] = 2 if long_active else 0
  values["HDA_LFA_SymSta"] = 2 if lat_active else 0
  # The scoped GV70/Sorento HEV stock cameras can request this popup with lateral control,
  # including while longitudinal control is active. Suppress only the observed
  # signature in the outgoing cluster copy;
  # retain raw camera evidence and all fault / hands-off popup identities.
  lfa = CS.lfa if suppress_camera_auto_disengage else None
  mdps = CS.mdps if suppress_camera_auto_disengage else None
  scc = CS.scc_control if suppress_camera_auto_disengage else None
  if (suppress_camera_auto_disengage and lat_active
      and values.get("HDA_InfoPUDis") == 3 and values.get("HDA_InfoPUDis1") == 0
      and values.get("HDA_LFA_WrnSnd") == 0
      and lfa is not None and lfa.get("FCA_SYSWARN") == 1 and lfa.get("VALUE63") == 15
      and mdps is not None and mdps.get("LKA_FAULT") == 0 and mdps.get("LFA2_FAULT") == 0
      and scc is not None and scc.get("SysFailState") == 0):
    values["HDA_InfoPUDis"] = 0
  if dm_alert in (1, 2, 3) and values.get("HDA_InfoPUDis") == 0 and values.get("HDA_InfoPUDis1") == 0:
    values["HDA_InfoPUDis"] = 5  # DBC: hands-off popup, without the sound of value 6
  return [packer.make_can_msg("LFAHDA_CLUSTER", CAN.ECAN, values, rx_counter=rx_counter)]

def _apply_driver_monitoring_alert(values, hud_control, stock):
  level = getattr(hud_control, "driverMonitoringAlert", 0)
  if level not in (1, 2, 3):
    return
  # Use the documented hands-on warning, red at terminal DM. Apply after the
  # legacy stock-warning filter, on a fresh copy each tick.
  # Keep OEM popup/sound precedence. The reported stock terminal-warning pair
  # is ALERTS_2=2 with SOUNDS_2=3 (DBC: constant chime).
  if stock["ALERTS_2"] in (7, 8, 9, 10, 14, 21):
    values["ALERTS_2"] = stock["ALERTS_2"]
    for i in range(1, 5):
      values[f"SOUNDS_{i}"] = stock[f"SOUNDS_{i}"]
  if values["ALERTS_2"] == 0:
    values["ALERTS_2"] = 2 if level == 3 else 1
    if level == 3 and all(values[f"SOUNDS_{i}"] == 0 for i in range(1, 5)):
      values["SOUNDS_2"] = 3


def _white_observed_lanes(values, stock, CS, hud, now):
  model = getattr(CS, "modelV2", None)
  if not stock:
    return
  probs = ()
  if (model is not None and now is not None and CS.out.canValid and not CS.out.canTimeout and model.timestampEof and
      0 <= now - model.timestampEof <= 250_000_000 and len(model.laneLineProbs) == 4):
    probs = model.laneLineProbs
  for index, side, departing, blindspot in ((1, "LEFT", hud.leftLaneDepart, CS.out.leftBlindspot),
                                           (2, "RIGHT", hud.rightLaneDepart, CS.out.rightBlindspot)):
    key = f"LANELINE_{side}"
    if departing or values[key] == 4:
      continue
    if stock[key] == 4:
      values[key] = 4
    elif blindspot:
      continue
    elif stock[key] not in (0, 2):
      values[key] = stock[key]
    elif stock[key] == 0 and values[key] in (0, 2):
      values[key] = 2 if probs and 0.5 <= probs[index] <= 1 else 0


def ev9_camera_cluster(CP):
  return getattr(CP, "carFingerprint", None) == CAR.KIA_EV9 and not (CP.flags & HyundaiFlags.CANFD_HDA2)


def ev9_hud_stock(CS, now):
  if not now or CS.adrv_0x161 is None or not CS.out.canValid or CS.out.canTimeout:
    return {}
  return _fresh_cluster_rx(getattr(CS, "cp_cam", None), "ADRV_0x161", 0x161, now)


def _ev9_animation(CS, CC, now, stock):
  # Only mirror an actual maneuver phase. A turn desire alone is not a lane change.
  out, md = CS.out, CS.modelV2
  if (not stock or not _centering_display_active(out, CC.latActive) or not math.isfinite(out.vEgo) or out.vEgo <= 0
      or md is None or md.meta.laneChangeState == LaneChangeState.off
      or CC.hudControl.driverMonitoringAlert or str(CC.hudControl.visualAlert) != "none"
      or stock["BACKGROUND"] in (4, 6) or stock["FCA_ICON"] or stock["FCA_ALT_ICON"] or stock["FCA_IMAGE"]
      or stock["BCA_LEFT"] or stock["BCA_RIGHT"] or any(stock[f"ALERTS_{i}"] for i in range(1, 6))):
    return 0
  animation = _fresh_cluster_rx(CS.cp_cam, "ADRV_0x1ea", 0x1ea, now)
  if animation and (animation["HDA_MODE2"] not in (0, 1, 2) or animation["AUTOLANECHANGE_MSG"]):
    return 0
  _, change = _sorento_lane_indications(CS, md.meta.desire.raw, now)
  if change:
    side = "LEFT" if change in (1, 3) else "RIGHT"
    if ((out.rightBlinker if side == "LEFT" else out.leftBlinker)
        or oem_bsd_indicator(getattr(CS, "cp_bsm", None), now, side)):
      return 0
  return change


def create_ev9_hud(packer, CS, CAN, CC, now, nav_lamp=0):
  stock = ev9_hud_stock(CS, now)
  if not stock:
    return []
  out, hud = CS.out, CC.hudControl
  active = _centering_display_active(out, CC.latActive)
  standby = out.latEnabled and not (out.steerFaultTemporary or out.steerFaultPermanent)
  values = stock.copy()
  # Leave warning and unknown icon codes intact. Cruise engagement is independent of LFA.
  if stock["LFA_ICON"] in (0, 1, 2):
    values["LFA_ICON"] = 2 if active else 1 if standby else 0
  if stock["LKA_ICON"] in (0, 3, 4):
    values["LKA_ICON"] = 4 if active else 3 if standby else 0
  values["NAV_ICON"] = stock["NAV_ICON"] or nav_lamp
  _apply_driver_monitoring_alert(values, hud, stock)
  warning = (out.stockFcw or out.stockAeb or str(hud.visualAlert) != "none" or stock["BACKGROUND"] in (4, 6)
             or stock["FCA_ICON"] or stock["FCA_ALT_ICON"] or stock["FCA_IMAGE"]
             or any(values[f"ALERTS_{i}"] for i in range(1, 6)))
  if not warning:
    cruise = CC.enabled and CC.longActive
    if not stock["BACKGROUND"] and (active or cruise):
      values["BACKGROUND"] = _select_cluster_background(cruise, active, False, 0)
    if cruise and not stock["CAR_CIRCLE"]:
      values["CAR_CIRCLE"] = 1
    change = _ev9_animation(CS, CC, now, stock)
    if change:
      side = "LEFT" if change in (1, 3) else "RIGHT"
      if not stock[f"LCA_{side}_ARROW"]:
        values[f"LCA_{side}_ARROW"] = 1
      if change in (3, 4) and not (stock["LANE_LEFT"] or stock["LANE_RIGHT"]):
        values[f"LANE_{side}"] = 1
      if stock["LANELINE_LEFT_POSITION"] == stock["LANELINE_RIGHT_POSITION"] == 15:
        values.update(_camera_lane_positions(CS.cp_cam, now))
    for side, blinker in (("LEFT", out.leftBlinker), ("RIGHT", out.rightBlinker)):
      if blinker and not stock[f"LCA_{side}_ARROW"]:
        values[f"LCA_{side}_ARROW"] = 1
      if not stock[f"BCA_{side}"] and oem_bsd_indicator(getattr(CS, "cp_bsm", None), now, side):
        values[f"BCA_{side}"] = 1
    model = getattr(CS, "modelV2", None)
    if active and model is not None and model.timestampEof and 0 <= now - model.timestampEof <= 250_000_000:
      _white_observed_lanes(values, stock, CS, hud, now)
      if (not change and not out.steeringPressed and not (out.leftBlinker or out.rightBlinker or hud.leftLaneDepart or hud.rightLaneDepart)
          and not (values["BCA_LEFT"] or values["BCA_RIGHT"] or out.leftBlindspot or out.rightBlindspot)
          and len(model.laneLineProbs) == 4 and all(0.5 <= model.laneLineProbs[i] <= 1 for i in (1, 2))
          and values["LANELINE_LEFT"] == values["LANELINE_RIGHT"] == 2):
        if not stock["CENTERLINE"]:
          values["CENTERLINE"] = 1
        if not (stock["LANELINE_CURVATURE"] or stock["LANELINE_CURVATURE_DIRECTION"]):
          values.update(_cluster_curve_fields(out.steeringAngleDeg) or {})
    if cruise:
      speed = hud.setSpeed * (CV.MS_TO_KPH if CS.is_metric else CV.MS_TO_MPH)
      if not (stock["SETSPEED"] or stock["SETSPEED_HUD"] or stock["vSetDis"]) and hud.speedVisible and 0.5 <= speed <= 255:
        values.update(SETSPEED=3, SETSPEED_HUD=3, vSetDis=int(speed + 0.5))
      if not (stock["DISTANCE"] or stock["DISTANCE_SPACING"] or stock["DISTANCE_CAR"]) and 1 <= hud.leadDistanceBars <= 4:
        values.update(DISTANCE=hud.leadDistanceBars, DISTANCE_SPACING=1, DISTANCE_CAR=2)
      radar = getattr(CS, "radarState", None)
      if not stock["TARGET"] and hud.leadVisible and _fresh_display_radar(radar, now):
        lead = _display_lead(radar)
        if lead is not None and lead.dRel <= 204.6:
          values.update(TARGET=1, TARGET_DISTANCE=lead.dRel)
  edits = {k: v for k, v in values.items() if stock[k] != v}
  return [_patch_cluster_frame(packer, CAN.ECAN, CS.cp_cam, "ADRV_0x161", 0x161, stock, edits)]


def create_lfa_icon_non_camera_scc(packer, CS, CAN, CC, *, ev6_hud=False, now_nanos=None, require_stock=False):
  ret = []
  if CS.adrv_0x161 is not None:
    values = copy.copy(CS.adrv_0x161)
    rx_counter = values.pop("COUNTER", None)

    lat_active = CC.latActive
    lat_enabled = CS.out.latEnabled

    values["LFA_ICON"] = 2 if lat_active else 1 if lat_enabled else 0
    values["LKA_ICON"] = 4 if lat_active else 3 if lat_enabled else 0

    if ev6_hud:
      stock = _fresh_cluster_rx(getattr(CS, "cp", None), "ADRV_0x161", 0x161, now_nanos)
      if require_stock and (not stock or not CS.out.canValid or CS.out.canTimeout):
        return []
      if stock and _centering_display_active(CS.out, lat_active):
        if stock["LANELINE_CURVATURE"] or stock["LANELINE_CURVATURE_DIRECTION"]:
          values.update({k: stock[k] for k in ("LANELINE_CURVATURE", "LANELINE_CURVATURE_DIRECTION")})
        elif not (values["LANELINE_CURVATURE"] or values["LANELINE_CURVATURE_DIRECTION"]):
          values.update(_cluster_curve_fields(CS.out.steeringAngleDeg))
      # NAV represents navigation-based cruise. Read its current OEM state,
      # including off, even when the rest of the HUD uses a cached template.
      nav_stock = stock or _fresh_cluster_rx(getattr(CS, "cp_cam", None), "ADRV_0x161", 0x161, now_nanos)
      values["NAV_ICON"] = nav_stock.get("NAV_ICON", 0) if CS.out.canValid and not CS.out.canTimeout else 0
      for key in ("LCA_LEFT_ICON", "LCA_RIGHT_ICON", "LCA_LEFT_ARROW", "LCA_RIGHT_ARROW"):
        if key in stock:
          values[key] = stock[key]
      hud = CC.hudControl
      if CC.longActive:
        speed = hud.setSpeed * (CV.MS_TO_KPH if CS.is_metric else CV.MS_TO_MPH)
        show_speed = hud.speedVisible and math.isfinite(speed) and 0 < speed <= 255
        values["SETSPEED"] = 3 if show_speed else 0
        values["vSetDis"] = int(speed + 0.5) if show_speed else 0
        lead_distance = hud.leadDistance
        show_lead = hud.leadVisible and math.isfinite(lead_distance) and 0 < lead_distance <= 204.6
        values["TARGET"] = int(show_lead)
        values["TARGET_DISTANCE"] = lead_distance if show_lead else 0
      if hud.lanesVisible:
        for side, visible, departing, blindspot in (("LEFT", hud.leftLaneVisible, hud.leftLaneDepart, CS.out.leftBlindspot),
                                                    ("RIGHT", hud.rightLaneVisible, hud.rightLaneDepart, CS.out.rightBlindspot)):
          # Preserve OEM warnings and prioritize the blind spot for each side.
          key = f"LANELINE_{side}"
          if visible and not departing and values[key] in (0, 1, 2):
            values[key] = 4 if blindspot else 6 if lat_active else 2
      _white_observed_lanes(values, stock, CS, hud, now_nanos)

    if not (ev6_hud and stock):
      if values["ALERTS_2"] in [1, 2, 5, 6, 10, 21, 22]:
        values["ALERTS_2"] = 0
        values["DAW_ICON"] = 0

      if values["ALERTS_1"] == 0:
        values["SOUNDS_1"] = 0
        values["SOUNDS_2"] = 0
        values["SOUNDS_4"] = 0

      if values["ALERTS_3"] in [3, 4, 11, 12, 13, 14, 17, 19, 26, 7, 8, 9, 10]:
        values["ALERTS_3"] = 0
        values["SOUNDS_3"] = 0

      if values["ALERTS_5"] in [1, 2, 3, 4, 5]:
        values["ALERTS_5"] = 0

    _apply_driver_monitoring_alert(values, getattr(CC, "hudControl", None), CS.adrv_0x161)
    ret.append(packer.make_can_msg("ADRV_0x161", CAN.ECAN, values, rx_counter=rx_counter))
  return ret

def _display_lead(radar_state):
  # Vehicle displays show the nearest valid control lead, including leadTwo.
  # Equal distances retain leadOne; this does not change radar/control roles.
  leads = (getattr(radar_state, name, None) for name in ("leadOne", "leadTwo"))
  return min((lead for lead in leads
              if lead is not None and lead.status and lead.dRel > 0
              and all(math.isfinite(v) for v in (lead.dRel, lead.yRel, lead.vRel))),
             key=lambda lead: lead.dRel, default=None)


def _display_lead_lateral(lead, model_v2):
  # Model position and the cluster use right-positive y; radar yRel is left-positive.
  lateral = -lead.yRel
  position = getattr(model_v2, "position", None)
  if position is not None:
    x, y = position.x, position.y
    if (len(x) >= 2 and len(x) == len(y)
        and all(math.isfinite(v) for v in x) and all(math.isfinite(v) for v in y)
        and all(x[i] > x[i - 1] for i in range(1, len(x)))):
      lateral -= float(np.interp(lead.dRel, x, y))
  return lateral


class DisplayLeadLateralFilter:
  """HUD-only path-relative lateral smoothing, updated once per control tick."""
  def __init__(self):
    self.filter = FirstOrderFilter(0.0, 0.4, DT_CTRL, initialized=False)
    self.target = None
    self.distance = None

  def update(self, radar_state, model_v2=None):
    lead = _display_lead(radar_state)
    if lead is None:
      self.filter.initialized = False
      self.target = self.distance = None
      return 0.0

    # A leadOne/leadTwo role change must not reset the same radar target.
    target = (getattr(lead, "radar", False), getattr(lead, "radarTrackId", -1))
    # Also reject a discontinuous range jump (reused track ID / vision-only lead).
    if target != self.target or (self.distance is not None and abs(lead.dRel - self.distance) > 5.0):
      self.filter.initialized = False
    self.target, self.distance = target, lead.dRel
    return self.filter.update(_display_lead_lateral(lead, model_v2))


def _apply_scc_lead(values, radar_state, model_v2=None, hud_lateral=None):
  lead = _display_lead(radar_state)
  # Match the stock no-object encoding; never retain an old camera target.
  values.update(ACC_ObjDist=204.6, ACC_ObjLatPos=0.0, ACC_ObjRelSpd=239.4, HUD_LEAD_INFO=0)
  if lead is not None:
    values["ACC_ObjDist"] = clip_float(lead.dRel, 0.1, 204.5)
    # Show the offset from the model path at the lead distance. Bound to
    # the signed 9-bit signal's representable range (0.1 scale, -20 offset).
    lateral = _display_lead_lateral(lead, model_v2) if hud_lateral is None else hud_lateral
    values["ACC_ObjLatPos"] = clip_float(lateral, -45.6, 5.5)
    values["ACC_ObjRelSpd"] = clip_float(lead.vRel, -170.0, 239.3)
    # Keep the OEM HUD/cluster lead white around standstill; relative-speed
    # noise near zero must not alternate white (2) and receding gray (1).
    values["HUD_LEAD_INFO"] = 1 if lead.vRel > 0.3 else 2


def create_acc_control_scc2(packer, CAN, enabled, accel_value_last, accel, stopping, gas_override, set_speed, hud_control, hyundai_jerk, CS,
                            stop_controller=None, hud_lateral=None, *, ev6_display=False, now_nanos=0, nav_lamp=0):

  if stop_controller is not None:
    stop_controller.stop_object_active = False
  if CS.scc_control is None:
    if stop_controller is not None:
      stop_controller.reset()
    return None, accel_value_last
  interlock_active = longitudinal_interlock_active(CS)
  soft_hold_active = CS.softHoldActive > 0 and CS.out.cruiseState.available
  acc_control_enabled = (enabled or soft_hold_active) and CS.out.cruiseState.available and CS.paddle_button_prev == 0 and not interlock_active
  enabled = acc_control_enabled

  acc_mode = 0 if not enabled else (2 if gas_override else 1)
  previous_value = accel_value_last

  if hyundai_jerk.carrot_cruise == 1:
    acc_mode = 4 if enabled else 0
    enabled = False
    accel = accel_value_last = 0.5

  elif hyundai_jerk.carrot_cruise == 2:
    accel = accel_value_last = hyundai_jerk.carrot_cruise_accel

  jerk_u = 2.0 if stopping or soft_hold_active else hyundai_jerk.jerk_u
  jerk_l = hyundai_jerk.jerk_l
  if not enabled or gas_override:
    a_val, a_raw = 0, 0
  else:
    a_raw = accel
    a_val = apply_accel_jerk_limit(a_raw, accel_value_last, jerk_u, jerk_l)

  values = copy.copy(CS.scc_control)
  rx_counter = values.pop("COUNTER", None)
  values["ACCMode"] = acc_mode
  values["MainMode_ACC"] = 1
  values["StopReq"] = 1 if acc_control_enabled and (stopping or soft_hold_active) else 0  # 1: Stop control is required, 2: Not used, 3: Error Indicator
  values["aReqValue"] = a_val
  values["aReqRaw"] = a_raw
  values["VSetDis"] = set_speed
  #values["JerkLowerLimit"] = jerk if enabled else 1
  #values["JerkUpperLimit"] = 3.0
  values["JerkLowerLimit"] = jerk_l if enabled else 1
  values["JerkUpperLimit"] = jerk_u
  values["DISTANCE_SETTING"] = hud_control.leadDistanceBars # + 5
  #values["DISTANCE_SETTING"] = hud_control.leadDistanceBars  + 5

  #values["ObjValid"] = 0
  #values["OBJ_STATUS"] =  2
  #values["NSCCOper"] = 1 if enabled else 0 # 0: off, 1: Ready, 2: Act, 3: Error Indicator
  #values["NSCCOnOff"] = 2  # 0: Default, 1: Off, 2: On, 3: Invalid
  #values["SET_ME_3"] = 0x3  # objRelsped와 충돌
  values["DriveMode"] = 0 # 0: Default, 1: Comfort Mode, 2:Normal mode, 3:Dynamic mode, reserved

  _apply_scc_lead(values, getattr(CS, "radarState", None), getattr(CS, "modelV2", None), hud_lateral)

  values["DriverAlert"] = 0   # 1: SCC Disengaged, 2: No SCC Engage condition, 3: SCC Disenganed when the vehicle stops

  values["TARGET_DISTANCE"] = CS.out.vEgo + 4.0 if math.isfinite(CS.out.vEgo) else 4.0

  if stop_controller is not None:
    values["InfoDisplay"] = 0
  elif values["InfoDisplay"] != 5:
    values["InfoDisplay"] = 4 if not interlock_active and stopping and CS.out.aEgo > -0.3 else 0

  values["TakeOverReq"] = 0    # 1: Takeover request, 2: Not used, 3: Error indicator , 이것이 켜지면 가속을 안하는듯함.
  #values["NEW_SIGNAL_4"] = 9 if hud_control.leadVisible else 0
  # AccelLimitBandUpper, Lower
  values["SysFailState"] = 0    # 1: Performance degredation, 2: system temporairy unavailble, 3: SCC Service required , 눈이 묻어 레이더오류시... 2가 됨. 이때 가속을 안함...

  values["AccelLimitBandUpper"] = 0.0   # 이값이 1.26일때 가속을 안하는 증상이 보임..
  values["AccelLimitBandLower"] = 0.0

  values["ZEROS_7"] = 0 if stop_controller is not None else 1
  apply_canfd_stopping(values, CS, stop_controller, accel, previous_value, jerk_u, jerk_l)

  if ev6_display:
    stock = _fresh_cluster_rx(getattr(CS, "cp_cam", None), "SCC_CONTROL", 0x1A0, now_nanos) if CS.out.canValid else {}
    braking_object = stop_controller is not None and values["ACCMode"] == 1 and values["StopReq"] == 1
    _copy_ev6_scc_display(values, stock, braking_object=braking_object)
    _show_nav_lamp(values, stock, getattr(CS, "cp_cam", None), now_nanos, nav_lamp)
  elif nav_lamp and CS.out.canValid and values["NSCCOnOff"] != 3:  # 3: reported as invalid
    _show_nav_lamp(values, CS.scc_control, None, now_nanos, nav_lamp)

  # OEM SCC_ObjSta=2 denotes an object controllable longitudinally. During a
  # final stop request, also promote a receding real lead from state 1. Keep
  # its measured kinematics and the existing no-lead state fallback.
  if stop_controller is not None and values["ACCMode"] == 1 and values["StopReq"] == 1 and values["HUD_LEAD_INFO"] in (0, 1):
    values["HUD_LEAD_INFO"] = 2

  if stop_controller is not None:
    stop_controller.stop_object_active = apply_signal_stop_object(values, CS, hud_control, stopping_controller=stop_controller)

  return packer.make_can_msg("SCC_CONTROL", CAN.ECAN, values), values["aReqValue"]

def create_acc_control(packer, CAN, enabled, accel_last, accel, stopping, gas_override, set_speed, hud_control, jerk_u, jerk_l, CS,
                       stop_controller=None, accel_value_last=None, *, ev6_display=False, now_nanos=0, nav_lamp=0):

  interlock_active = longitudinal_interlock_active(CS)
  soft_hold_active = CS.softHoldActive > 0 and CS.out.cruiseState.available
  acc_control_enabled = (enabled or soft_hold_active) and CS.out.cruiseState.available and not interlock_active
  enabled = acc_control_enabled
  jerk = 5
  jn = jerk / 50
  if not enabled or gas_override:
    a_val, a_raw = 0, 0
  else:
    a_raw = accel
    a_val = np.clip(accel, accel_last - jn, accel_last + jn)

  values = {
    "ACCMode": 0 if not enabled else (2 if gas_override else 1),
    "MainMode_ACC": 1,
    "StopReq": 1 if acc_control_enabled and (stopping or soft_hold_active) else 0,
    "aReqValue": a_val,
    "aReqRaw": a_raw,
    "VSetDis": set_speed,
    #"JerkLowerLimit": jerk if enabled else 1,
    #"JerkUpperLimit": 3.0,
    "JerkLowerLimit": jerk_l if enabled else 1,
    "JerkUpperLimit": jerk_u,

    "ACC_ObjDist": 1,
    #"ObjValid": 0,
    #"OBJ_STATUS": 2,
    "NSCCOper": 0,
    "NSCCOnOff": 2,
    "DriveMode": 0,
    #"SET_ME_3": 0x3,
    "ACC_ObjLatPos": 0x64,
    "DISTANCE_SETTING": hud_control.leadDistanceBars, # + 5,
    "InfoDisplay": 0 if stop_controller is not None else (
      4 if not interlock_active and stopping and CS.out.cruiseState.standstill else 0),
    "ZEROS_7": 0,
  }

  # accel_last is the legacy raw target, not necessarily the previous SCC
  # output. Keep ordinary packet limiting; anchor recovery to the returned value.
  previous_value = accel_last if accel_value_last is None else accel_value_last
  apply_canfd_stopping(values, CS, stop_controller, accel, previous_value, jerk_u, jerk_l)
  if ev6_display:
    parser = getattr(CS, "cp", None)
    stock = _fresh_cluster_rx(parser, "SCC_CONTROL", 0x1A0, now_nanos) if CS.out.canValid else {}
    _copy_ev6_scc_display(values, stock)
    if CS.out.canValid and not stock and not values["StopReq"]:  # here the ECU still owns the lamp while it reports
      _show_nav_lamp(values, stock, parser, now_nanos, nav_lamp)
  elif nav_lamp and CS.out.canValid:
    parser = getattr(CS, "cp", None)
    if not _fresh_cluster_rx(parser, "SCC_CONTROL", 0x1A0, now_nanos):  # never beside an ECU that still reports
      _show_nav_lamp(values, {}, parser, now_nanos, nav_lamp)
  return packer.make_can_msg("SCC_CONTROL", CAN.ECAN, values), values["aReqValue"]


def create_spas_messages(packer, CAN, frame, left_blink, right_blink):
  ret = []

  values = {
  }
  ret.append(packer.make_can_msg("SPAS1", CAN.ECAN, values))

  blink = 0
  if left_blink:
    blink = 3
  elif right_blink:
    blink = 4
  values = {
    "BLINKER_CONTROL": blink,
  }
  ret.append(packer.make_can_msg("SPAS2", CAN.ECAN, values))

  return ret


def create_fca_warning_light(CP, packer, CAN, frame):
  ret = []
  if CP.flags & HyundaiFlags.CAMERA_SCC:
    return ret

  if frame % 2 == 0:
    values = {
      'AEB_SETTING': 0x1,  # show AEB disabled icon
      'SET_ME_2': 0x2,
      'SET_ME_FF': 0xff,
      'SET_ME_FC': 0xfc,
      'SET_ME_9': 0x9,
      #'DATA102': 1,
    }
    ret.append(packer.make_can_msg("ADRV_0x160", CAN.ECAN, values))
  return ret

def create_tcs_messages(packer, CAN, CS):
  ret = []
  if CS.tcs is not None:
    values = copy.copy(CS.tcs)
    # Keep an independent TX sequence even when the latest RX snapshot repeats or skips.
    rx_counter = values.pop("COUNTER", None)
    values["DriverBraking"] = 0
    values["NEW_SIGNAL_20"] = 0
    values["NEW_SIGNAL_11"] = 0
    values["DriverBrakingLowSens"] = 0
    #values["NEW_SIGNAL_1"] = 0 # accel과 관련..  옆두부 꺼지는것과 관련? 확인필요
    #values["ACC_REQ"] = 1 # 옆두부 꺼지는것과 관련? 확인필요.. 항상 켜지게함..
    values["NEW_SIGNAL_1"] = 0 if values["ACC_REQ"] == 1 else 1 # 옆두부..
    ret.append(packer.make_can_msg("TCS", CAN.CAM, values, rx_counter=rx_counter))
  return ret

def forward_button_message(packer, CAN, frame, CS, cruise_button, MainMode_ACC_trigger, LFA_trigger):
  ret = []
  if frame % 2 == 0:
    if CS.cruise_buttons_msg is not None:
      values = copy.copy(CS.cruise_buttons_msg)
      # A held MAIN is reported on this bit and switches some clusters to LIMIT mode.
      values["NORMAL_CRUISE_MAIN_BTN"] = 0
      #rx_counter = values.pop("COUNTER", None)
      cruise_button_driver = values["CRUISE_BUTTONS"]
      if cruise_button_driver == 0:
        values["CRUISE_BUTTONS"] = cruise_button
      if MainMode_ACC_trigger > 0:
        #values["ADAPTIVE_CRUISE_MAIN_BTN"] = 1
        pass
      elif LFA_trigger > 0:
        values["LFA_BTN"] = 1

      #ret.append(packer.make_can_msg(CS.cruise_btns_msg_canfd, CAN.CAM, values, rx_counter = rx_counter))
      ret.append(packer.make_can_msg(CS.cruise_btns_msg_canfd, CAN.CAM, values))
  return ret

def _fresh_cluster_rx(parser, name, address, now_nanos=None):
  if parser is not None:
    stamp = parser.ts_nanos.get(name, {}).get("COUNTER", 0)
    if (stamp and 0 <= parser._last_update_nanos - stamp <= 150_000_000
        and (now_nanos is None or 0 <= now_nanos - stamp <= 150_000_000)
        and len(parser.dat.get(address, b"")) == 32):
      return parser.vl[name]
  return {}


def _show_nav_lamp(values, stock, parser, now, lamp):
  """Only fills the dark NAV lamp of the ADAS ECU. Its own ready, active and error states stay."""
  if lamp and values["ACCMode"] in (1, 2) and not values["NSCCOper"] and (stock or _ev6_indicator_fallback_allowed(parser, "SCC_CONTROL", now)):
    values.update(NSCCOper=lamp, NSCCOnOff=2)


def _copy_ev6_scc_display(values, stock, *, braking_object=False):
  values["NSCCOper"] = stock.get("NSCCOper", 0)
  values["NSCCOnOff"] = stock.get("NSCCOnOff", 0)
  # During an active camera-SCC stop the brake ECU consumes this same object.
  if not braking_object:
    values.update(HUD_LEAD_INFO=stock.get("HUD_LEAD_INFO", 0), ACC_ObjDist=stock.get("ACC_ObjDist", 204.6),
                  ACC_ObjRelSpd=stock.get("ACC_ObjRelSpd", 239.4), ACC_ObjLatPos=stock.get("ACC_ObjLatPos", 0.))


def _ev6_indicator_fallback_allowed(parser, name, now):
  if parser is None:
    return False
  stamp = parser.ts_nanos.get(name, {}).get("COUNTER", 0)
  if not stamp:
    return True
  if now - stamp < 1_000_000_000:
    return False
  last = parser.vl[name]
  if name == "SCC_CONTROL":
    return (last["NSCCOper"] != 3 and last["NSCCOnOff"] in (0, 2) and
            not (last["SysFailState"] or last["TakeOverReq"] or last["DriverAlert"]))
  return last["HDA_MODE2"] in (0, 1, 2, 3) and not last["AUTOLANECHANGE_MSG"]


_CCNC_SCENE_TYPES = {"box": 1, "scan": 1, "car": 3, "van": 3, "bus": 1, "truck": 5, "person": 7, "bicycle": 9, "motorcycle": 11}


def _fill_cluster_scene(values, stock, slots, *, ccnc, other_stock=None, generated=False):
  if (not stock and not generated) or not slots:
    return
  for side, (distance, lateral, kind) in slots.items():
    detect = f"{side}_DETECT"
    if stock.get(detect) or (other_stock and other_stock.get(detect)):
      continue
    if side != "FF" and distance < 2:
      # At the front/rear handoff the camera or the other display frame
      # may already show this neighbour on the opposite side of x=0.
      opposite = side[0] + ("R" if side[1] == "F" else "F") + "_DETECT"
      if any(src and src.get(opposite) and 0 < src.get(opposite+"_DISTANCE", 0) < 2-distance
             and abs(src.get(opposite+"_LATERAL", 0)-lateral) < 1.2 for src in (stock, other_stock, values)):
        continue
    if side == "FF" and (not ccnc or stock.get("FF_DETECT_ALT")):
      continue
    # ADRV can show a neutral neighbour icon, but has no two-wheeler or pedestrian symbols.
    if not ccnc and kind in ("person", "bicycle", "motorcycle"):
      continue
    d_key = f"{side}_DISTANCE" if side == "FF" else f"{side}_DETECT_DISTANCE"
    y_key = f"{side}_LATERAL" if side == "FF" else f"{side}_DETECT_LATERAL"
    if values.get(detect):
      if abs(values[d_key] - distance) < 2 and abs(values[y_key] - lateral) < 1.2:
        if ccnc and values[detect] in (1, 2) and kind not in ("box", "scan"):
          values[detect] = _CCNC_SCENE_TYPES[kind] + int(values[detect] == 2)
        continue
      # Keep the selected centre lead and highlighted objects. Only a nearer
      # neighbour can replace a neutral, host-derived side marker in a free OEM slot.
      if side == "FF" or values[detect] != 1 or distance + (5 if kind == "scan" else 2) >= values[d_key]:
        continue
    values.update({detect: _CCNC_SCENE_TYPES[kind] if ccnc else 1, d_key: distance, y_key: lateral})


V_CRUISE_UNSET = 255  # as in the driving software


class LaneChangeLamp:
  """HDA_MODE2, the lane change icon between the steering wheel and the lane icon: 0 dark, 1 grey while we steer,
  2 green while a lane change with the blinker is possible."""
  MIN_SPEED = 30 * CV.KPH_TO_MS   # as LANE_CHANGE_SPEED_MIN of the driving software
  ON, OFF = 500_000_000, 1_500_000_000  # ns a state has to last

  def __init__(self):
    self.green, self.since = False, None

  def update(self, CS, CC, now):
    out, model = CS.out, getattr(CS, "modelV2", None)
    if not _centering_display_active(out, CC.latActive):
      self.green, self.since = False, None
      return 0
    ready = False
    if model is not None and model.timestampEof and 0 <= now - model.timestampEof <= 250_000_000:
      meta = model.meta
      changing = meta.laneChangeState in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing)
      ready = changing or (out.vEgo >= self.MIN_SPEED and not getattr(CS, "trailer_connected", False)
                           and (meta.laneChangeAvailableLeft or meta.laneChangeAvailableRight))
    if ready == self.green:
      self.since = None
    elif self.since is None:
      self.since = now
    elif now - self.since >= (self.ON if ready else self.OFF):
      self.green, self.since = ready, None
    return 2 if self.green else 1


def _ev6_three_lane_message(packer, bus, parser, now, corners, *, hold=None, camera=False, changing=0, show_check=False, lane_curve=None,
                            scene_slots=None, lane_camera=None, assist=0):
  name = "ADRV_0x1ea"
  stock = _fresh_cluster_rx(parser, name, 0x1EA, now)
  if camera and not stock:
    # Panda can forward the next original without a stale host replacement.
    return []
  edits = {}
  if corners is not None:
    corners.fill(edits, now, stock=stock)
  if scene_slots and stock:
    _fill_cluster_scene(edits, stock, scene_slots, ccnc=False, other_stock=_fresh_cluster_rx(parser, "CCNC_0x162", 0x162, now))
  elif scene_slots and not camera and _ev6_indicator_fallback_allowed(parser, name, now):
    # EV6 ADAS can already own the 1EA frame without a camera template.
    _fill_cluster_scene(edits, {}, _adrv_neighbors(scene_slots), ccnc=False, generated=True,
                        other_stock=_fresh_cluster_rx(parser, "CCNC_0x162", 0x162, now))
  # These two fields command physical lamps. Keep their existing owner on
  # camera wiring, and keep both released on the ADAS-generated frame.
  edits.update(LEFT_BLINK_HOLD=int(hold == 3), RIGHT_BLINK_HOLD=int(hold == 4))
  icon = getattr(scene_slots, "code", None)  # the test in P of what the codes look like, see car/cluster_icon_test.py
  if icon is not None:
    edits.update(LF_DETECT=icon, LF_DETECT_DISTANCE=8., LF_DETECT_LATERAL=3., RF_DETECT=1, RF_DETECT_DISTANCE=8., RF_DETECT_LATERAL=3.)
  if not stock:
    # LANE_CHANGING animates the car; HDA_MODE2 reports the OEM assist lamp.
    if (changing in (3, 4) or lane_curve) and _ev6_indicator_fallback_allowed(parser, name, now):
      if changing in (3, 4):
        edits["LANE_CHANGING"] = changing
        positions = _camera_lane_positions(lane_camera, now)
        if len(positions) == 2:
          edits.update(positions)
      if lane_curve:
        edits.update(lane_curve)
    if assist and _ev6_indicator_fallback_allowed(parser, name, now):
      edits["HDA_MODE2"] = assist
    return [packer.make_can_msg(name, bus, {"SET_ME_FF": 0xff, **edits})]

  # The ADAS ECU leaves this lamp dark while we steer. Its own states, faults and messages stay.
  if assist and stock["HDA_MODE2"] == 0 and not stock["AUTOLANECHANGE_MSG"]:
    edits["HDA_MODE2"] = assist
  if camera and stock["LANE_CHANGING"] == 0 and stock["HDA_MODE2"] in (0, 1, 2) and not stock["AUTOLANECHANGE_MSG"]:
    if changing in (3, 4) or (show_check and changing in (1, 2)):
      edits["LANE_CHANGING"] = changing
  if (lane_camera is not None and stock["HDA_MODE2"] in (0, 1, 2)
      and not stock["AUTOLANECHANGE_MSG"] and stock["LANE_CHANGING"] in (0, changing)
      and stock["LANELINE_LEFT_POSITION"] == stock["LANELINE_RIGHT_POSITION"] == 15):
    positions = _camera_lane_positions(lane_camera, now)
    if positions:
      edits.update(positions)
      if changing in (3, 4):
        edits["LANE_CHANGING"] = changing
  if (lane_curve and stock["HDA_MODE2"] in (0, 1, 2) and not stock["AUTOLANECHANGE_MSG"]
      and not (stock["LANELINE_CURVATURE"] or stock["LANELINE_CURVATURE_DIRECTION"])):
    edits.update(lane_curve)

  # Start with the validated wire image so unknown bits, HDA_MODE2 (including
  # cancel/fault), lane geometry and all occupied/hidden OEM slots survive.
  return [_patch_cluster_frame(packer, bus, parser, name, 0x1EA, stock, edits)]


def _patch_cluster_frame(packer, bus, parser, name, address, stock, edits):
  # The DBC loader imports this module to register Hyundai's checksum.
  from opendbc.can.packer import set_value
  from opendbc.can.parser import get_raw_value

  _, packed, _ = packer.make_can_msg(name, bus, edits, rx_counter=stock["COUNTER"])
  data = bytearray(parser.dat[address])
  sigs = packer.dbc.addr_to_msg[address].sigs
  for field in edits:
    set_value(data, sigs[field], get_raw_value(packed, sigs[field]))
  data[2] = packed[2]
  data[:2] = hkg_can_fd_checksum(address, None, data).to_bytes(2, "little")
  return address, bytes(data), bus


def ev6_cluster_corners(parser, now_nanos=None):
  source = _fresh_cluster_rx(parser, "ADRV_0x1ea", 0x1EA, now_nanos)
  if not source:
    return {}
  corners = {}
  for side in ("LF", "RF", "LR", "RR"):
    kind = source[f"{side}_DETECT"]
    distance = source[f"{side}_DETECT_DISTANCE"]
    lateral = source[f"{side}_DETECT_LATERAL"]
    # ADRV class 4 is hidden. Rear raw distances 249/250 and full scale
    # do not locate an object, even when a previous class remains in the slot.
    if (kind in (1, 2, 3) and 0 < lateral <= 12.7 and 0 < distance < 204.6 and
        (side in ("LF", "RF") or (distance < 25.5 and round(distance * 10) not in (249, 250)))):
      corners[f"{side}_DETECT"] = kind
      corners[f"{side}_DETECT_DISTANCE"] = distance
      corners[f"{side}_DETECT_LATERAL"] = lateral
  return corners


def _fresh_display_radar(radar, now_nanos):
  return (radar is not None and radar.mdMonoTime and 0 <= now_nanos - radar.mdMonoTime <= 250_000_000
          and healthy_radar(radar.radarErrors))


def _add_front_neighbors(values, radar, now_nanos):
  if not _fresh_display_radar(radar, now_nanos):
    return
  for side, sign, leads in (("LF", 1, radar.leadsLeft), ("RF", -1, radar.leadsRight)):
    if values.get(f"{side}_DETECT"):
      continue
    candidates = (lead for lead in leads if lead.status and lead.radar and 1 <= lead.dRel <= 110 and 0.1 <= sign * lead.yRel <= 12.7)
    nearest = min(candidates, key=lambda lead: lead.dRel, default=None)
    if nearest is not None:
      values[f"{side}_DETECT"] = 1
      values[f"{side}_DETECT_DISTANCE"] = nearest.dRel
      values[f"{side}_DETECT_LATERAL"] = sign * nearest.yRel


SECOND_LEAD_GAP = 7.  # m, nearer it is another echo of the same vehicle


def _second_lead(shown, stock, radar, model_v2, now_nanos):
  """The next vehicle ahead of our lead for its second centre slot, as a plain box. The vehicle's own entries always stay."""
  if (not shown["FF_DETECT"] or shown["FF_DETECT_ALT"] or stock.get("FF_DETECT_ALT") or not 0 < shown["FF_DISTANCE"] < 100
      or not _fresh_display_radar(radar, now_nanos)):
    return {}
  best = None
  for lead in (radar.leadTwo, *radar.leadsCenter):
    if (lead.status and lead.radar and math.isfinite(lead.dRel) and shown["FF_DISTANCE"] + SECOND_LEAD_GAP <= lead.dRel <= 110
        and lead.vLead > 1. and (best is None or lead.dRel < best.dRel)):
      lateral = _display_lead_lateral(lead, model_v2)
      if abs(lateral) <= 1.6:
        best, side = lead, lateral
  return {} if best is None else {"FF_DETECT_ALT": 1, "FF_DISTANCE_ALT": best.dRel, "FF_LATERAL_ALT": clip_float(side, -6.4, 6.3)}


def _add_ev6_vision_neighbor(values, model, now_nanos, *, center=False):
  # Display only the present lead observation, within two observed adjacent-lane boundaries.
  if model is None or not model.timestampEof or not 0 <= now_nanos - model.timestampEof <= 250_000_000:
    return
  if not len(model.leadsV3) or len(model.laneLines) != 4 or len(model.laneLineProbs) != 4:
    return
  lead = model.leadsV3[0]
  if not (lead.prob > 0.5 and len(lead.x) and len(lead.y) and len(lead.yStd)):
    return
  x, y, uncertainty = lead.x[0], lead.y[0], lead.yStd[0]
  distance = x - 1.52  # camera to radar longitudinal reference, metres
  if not (1 <= distance <= 110 and abs(y) <= 12.7 and 0 <= uncertainty <= 1):
    return
  side, indices = ("LF", (0, 1)) if y < 0 else ("RF", (2, 3))
  if center:
    side, indices = "FF", (1, 2)
  if values.get(f"{side}_DETECT"):
    return
  bounds = []
  for i in indices:
    line = model.laneLines[i]
    xs, ys = list(line.x), list(line.y)
    if not model.laneLineProbs[i] >= 0.5 or len(xs) < 2 or len(xs) != len(ys) or not xs[0] <= x <= xs[-1]:
      return
    if not all(a < b for a, b in zip(xs, xs[1:])):
      return
    bounds.append(float(np.interp(x, xs, ys)))
  left, right = bounds
  margin = max(0.3, uncertainty)
  if 2.4 <= right - left <= 5.0 and left + margin < y < right - margin:
    if center:
      lateral = y - (left + right) / 2
      if -6.4 <= lateral <= 6.3:
        values.update(FF_DETECT=1, FF_DISTANCE=distance, FF_LATERAL=lateral)
    else:
      values[f"{side}_DETECT"] = 1
      values[f"{side}_DETECT_DISTANCE"] = distance
      values[f"{side}_DETECT_LATERAL"] = abs(y)


def _adrv_neighbors(slots):
  # The forward camera may fill either front slot. Behind the camera,
  # keep the existing requirement for a confirmed rear sector track.
  return {key: value for key, value in (slots or {}).items()
          if key in ("LF", "RF") or (key in ("LR", "RR") and value[2] == "scan")}


def create_adrv_messages(CP, packer, CAN, frame, corner_parser=None, *, now_nanos=0, corners=None, changing=0, centering_state=None, scene_slots=None,
                         lane_camera=None, assist=0):
  # messages needed to car happy after disabling
  # the ADAS Driving ECU to do longitudinal control

  ret = []

  if not CP.flags & HyundaiFlags.CAMERA_SCC:
    values = {}

    ret.extend(create_fca_warning_light(CP, packer, CAN, frame))
    if frame % 5 == 0:
      values = {
        #'HDA_MODE1': 0x8,
        'HDA_MODE2': max(1, assist),
        #'SET_ME_1C': 0x1c,
        'SET_ME_FF': 0xff,
        #'SET_ME_TMP_F': 0xf,
        #'SET_ME_TMP_F_2': 0xf,
        #'DATA26': 1,  #1
        #'DATA32': 5,  #5
      }
      if getattr(CP, "carFingerprint", None) != CAR.KIA_EV6:
        scene_slots = _adrv_neighbors(scene_slots) if kia_hda2(CP) else None
      if has_hda2_cluster(CP) and (CP.carFingerprint == CAR.KIA_EV6 or _fresh_cluster_rx(corner_parser, "ADRV_0x1ea", 0x1ea, now_nanos)):
        curve = (_cluster_curve_fields(centering_state.steeringAngleDeg)
                 if centering_state is not None and _centering_display_active(centering_state, True) else None)
        ret.extend(_ev6_three_lane_message(packer, CAN.ECAN, corner_parser, now_nanos, corners, changing=changing, lane_curve=curve,
                                           scene_slots=scene_slots, lane_camera=lane_camera, assist=assist))
      else:
        if scene_slots and kia_hda2(CP):
          stock = _fresh_cluster_rx(corner_parser, "ADRV_0x1ea", 0x1ea, now_nanos)
          _fill_cluster_scene(values, stock, scene_slots, ccnc=False,
                              other_stock=_fresh_cluster_rx(corner_parser, "CCNC_0x162", 0x162, now_nanos))
        ret.append(packer.make_can_msg("ADRV_0x1ea", CAN.ECAN, values))

      values = {
        'SET_ME_E1': 0xe1,
        #'SET_ME_3A': 0x3a,
        'TauGapSet' : 1,
        'NEW_SIGNAL_2': 3,
      }
      ret.append(packer.make_can_msg("ADRV_0x200", CAN.ECAN, values))

    if frame % 20 == 0:
      values = {
        'SET_ME_15': 0x15,
      }
      ret.append(packer.make_can_msg("ADRV_0x345", CAN.ECAN, values))

    if frame % 100 == 0:
      values = {
        'SET_ME_22': 0x22,
        'SET_ME_41': 0x41,
      }
      ret.append(packer.make_can_msg("ADRV_0x1da", CAN.ECAN, values))

  return ret

## carrot
def alt_cruise_buttons(packer, CP, CAN, buttons, cruise_btns_msg, cnt):
  cruise_btns_msg["CRUISE_BUTTONS"] = buttons
  cruise_btns_msg["COUNTER"] = (cruise_btns_msg["COUNTER"] + 1 + cnt) % 256
  bus = CAN.ECAN if CP.flags & HyundaiFlags.CANFD_HDA2 else CAN.CAM
  return packer.make_can_msg("CRUISE_BUTTONS_ALT", bus, cruise_btns_msg)

_native = None


def hkg_can_fd_checksum(address: int, sig, d: bytearray) -> int:
  global _native
  if _native is None:
    from opendbc.can import native as _native  # imported late, the DBC loader imports this module
  if _native.hkg_can_fd_checksum is not None:
    return _native.hkg_can_fd_checksum(address, sig, d)
  return _hkg_can_fd_checksum_python(address, sig, d)


def _hkg_can_fd_checksum_python(address: int, sig, d: bytearray) -> int:
  crc = 0
  for i in range(2, len(d)):
    crc = ((crc << 8) ^ CRC16_XMODEM[(crc >> 8) ^ d[i]]) & 0xFFFF
  crc = ((crc << 8) ^ CRC16_XMODEM[(crc >> 8) ^ ((address >> 0) & 0xFF)]) & 0xFFFF
  crc = ((crc << 8) ^ CRC16_XMODEM[(crc >> 8) ^ ((address >> 8) & 0xFF)]) & 0xFFFF
  if len(d) == 8:
    crc ^= 0x5F29
  elif len(d) == 16:
    crc ^= 0x041D
  elif len(d) == 24:
    crc ^= 0x819D
  elif len(d) == 32:
    crc ^= 0x9F5B
  return crc


def _get_desire_and_lane_changing(md):
  desire = 0
  lane_changing = 0
  if md is not None:
    desire = md.meta.desire.raw
    ds = md.meta.desireState
    if len(ds) > 4:
      if ds[1] > 0.9: lane_changing = 1
      if ds[2] > 0.9: lane_changing = 2
      if ds[3] > 0.9: lane_changing = 3
      if ds[4] > 0.9: lane_changing = 4
  return desire, lane_changing

BLINK_HOLD_CROSS_NEAR_M = 1.0     # the target-side line came this close to the car centre ...
BLINK_HOLD_CROSS_JUMP_M = 1.5     # ... then moved this far away again: the model relabelled it, the centre is across
BLINK_HOLD_RELEASE_PROGRESS = 0.6  # release once the car centre has moved this fraction of a lane width into the new lane


def _blink_hold_side(md, desire, state):
  """Turn-signal hold for ADRV_0x1ea: 3 (left), 4 (right) or 0.

  DesireHelper's request (modelV2.meta.laneChangeBlinkerHold) wins: it holds the lamp while a lever-requested
  change waits (LaneChangeLeverWait) and while a next change asked for during this one is queued. Otherwise the
  current change decides (_blink_hold_change).
  """
  change_hold = _blink_hold_change(md, desire, state)
  meta = getattr(md, "meta", None) if md is not None else None
  requested = str(getattr(meta, "laneChangeBlinkerHold", "none"))
  return 3 if requested == "left" else 4 if requested == "right" else change_hold


def _blink_hold_change(md, desire, state):
  """Hold for the current lane change: 3 (left), 4 (right) or 0.

  Held for the whole confirmed lane change (desire 3/4 = starting + finishing, same as the green
  cluster lane) instead of the model's desireState > 0.9, which falls ~2 s before the change ends and
  let the lamp stop mid-change (2026-09-19 drive: hold covered 49-65 % of the change). Released once the
  model's lane lines show the car centre 60 % of a lane width over (the crossed line, now on the other
  side, 0.1 lane width away), so the lamp does not keep flashing ~2 s after the car is already in the new
  lane. Without a detectable crossing the hold lasts to the end of the desire.
  """
  if desire not in (3, 4):
    state.update(crossed=False, released=False, y_min=None)
    return 0
  if state.get("released"):
    return 0
  lines = getattr(md, "laneLines", None) if md is not None else None
  if lines is not None and len(lines) >= 3 and len(lines[1].y) and len(lines[2].y):
    target, other = (1, 2) if desire == 3 else (2, 1)
    y_target, y_other = float(lines[target].y[0]), float(lines[other].y[0])
    # The relabel is spread over 2-3 model frames (e.g. -0.28 -> -1.36 -> -3.46 m), so compare with the
    # closest approach instead of the previous frame.
    y_min = abs(y_target) if state.get("y_min") is None else min(state["y_min"], abs(y_target))
    state["y_min"] = y_min
    if not state.get("crossed") and y_min < BLINK_HOLD_CROSS_NEAR_M and abs(y_target) - y_min > BLINK_HOLD_CROSS_JUMP_M:
      state["crossed"] = True
    lane_width = abs(y_target) + abs(y_other)
    if state.get("crossed") and abs(y_other) >= (BLINK_HOLD_RELEASE_PROGRESS - 0.5) * lane_width:
      state["released"] = True
      return 0
  return desire


def _apply_lane_desire(values, desire):
  #values['LANE_CHANGING'] = 0

  if desire == 1:  # 좌회전
    values['LANE_CHANGING'] = 1
    values["LANELINE_CURVATURE"] = 15
    values["LANELINE_CURVATURE_DIRECTION"] = 0

  elif desire == 2:  # 우회전
    values['LANE_CHANGING'] = 2
    values["LANELINE_CURVATURE"] = 15
    values["LANELINE_CURVATURE_DIRECTION"] = 1

  elif desire == 3:  # 좌차선변경
    values['LANE_CHANGING'] = 3

  elif desire == 4:  # 우차선변경
    values['LANE_CHANGING'] = 4

def _suppress_trailer_mode_warning(values, CS):
  # Logs from IONIQ 9 show ALERTS_5=6 is the periodic
  # "driver assistance limited in trailer mode" popup.
  if CS.trailer_connected and values.get("ALERTS_5") == 6:
    values["ALERTS_5"] = 0


def _hide_replaced_adas_service_warning(values):
  # Openpilot replaces the stock lane-change/highway-driving control path, so
  # the camera can latch their service-required flags during low-speed turns.
  # Preserve blocked-sensor warnings and unrelated DAS faults. The original
  # camera-side message remains available in logcan for diagnosis.
  service_warning_hidden = False
  for fault in ("FAULT_LCA", "FAULT_HDA"):
    if values.get(fault) == 1:
      values[fault] = 0
      service_warning_hidden = True

  if service_warning_hidden and values.get("FAULT_DAS") == 1:
    values["FAULT_DAS"] = 0


def _select_cluster_background(cruise_enabled, lat_active, paddle_pressed, paddle_mode, turning=False):
  # Reuse the existing flashing-red background to identify an active model turn.
  if (lat_active and turning) or (paddle_mode > 0 and paddle_pressed):
    return 6
  return 1 if cruise_enabled else 3 if lat_active else 7


def _apply_cluster_lane_lines(values, CS, lat_active, desire):
  curvature = round(CS.out.steeringAngleDeg / 3)
  mag = min(abs(curvature), 15)
  curv = mag + (-1 if curvature < 0 else 0)
  direction = 1 if curvature < 0 else 0
  values["LANELINE_CURVATURE"] = curv if lat_active else 0
  values["LANELINE_CURVATURE_DIRECTION"] = direction if lat_active else 0
  if desire:
    _apply_lane_desire(values, desire)


def _normalize_cluster_corner_objects(values, *, ccnc=False):
  # EV5 can report 0x162 corner geometry with DETECT=0 while 0x1ea marks it visible.
  # Use nonzero corner distance to show a gray car, including those hidden types.
  # 0x1ea uses different enums; retain its legacy hidden-to-visible normalization.
  # Neither message blinks or clamps the received distance.
  for side in ("LF", "RF", "LR", "RR"):
    key = f"{side}_DETECT"
    if values[f"{side}_DETECT_DISTANCE"] != 0 and (ccnc or values[key] >= 4):
      values[key] = 3 if ccnc else 1


def _convert_ccnc_front_box_to_car(values):
  # Preserve the current front-lead presentation independently of corner objects.
  if values["FF_DETECT"] in (1, 2):
    values["FF_DETECT"] += 2


def _apply_ccnc_lead(values, radar_state, enabled, model_v2=None, hud_lateral=None, *, use_box=False):
  lead = _display_lead(radar_state)
  if lead is None:
    values.update(FF_DETECT=0, FF_DISTANCE=204.6, FF_LATERAL=0.0)
    return

  # The DBC exposes FF_LATERAL as unsigned, but OEM negative positions are
  # encoded in 7-bit two's complement (e.g. 11.6 represents -1.2 m).
  stock_lateral = values["FF_LATERAL"]
  if stock_lateral >= 6.4:
    stock_lateral -= 12.8
  lateral = _display_lead_lateral(lead, model_v2)
  same_object = (values["FF_DETECT"] != 0
                 and abs(values["FF_DISTANCE"] - lead.dRel) <= 3.0
                 and abs(stock_lateral - lateral) <= 1.0)
  # Radar leads have no object class. Retain the OEM class only for a matching
  # target. Sorento and EV6 have dedicated grey/white unclassified box icons.
  if not same_object:
    values["FF_DETECT"] = (1 if use_box else 3) + int(enabled)
  values["FF_DISTANCE"] = clip_float(lead.dRel, 0.1, 204.5)
  # Match the OEM object using current geometry, independently of display lag.
  values["FF_LATERAL"] = clip_float(lateral if hud_lateral is None else hud_lateral, -6.4, 6.3)


def _cluster_cruise_display(CS, CC, hud_control, display_lead):
  lead_visible = display_lead is not None
  lead_distance = clip_float(display_lead.dRel, 0.1, 204.5) if lead_visible else 0.0
  lat_active = CC.latActive
  main_enabled = CS.out.cruiseState.available
  cruise_enabled = CC.enabled
  lat_enabled = CS.out.latEnabled
  nav_active = hud_control.activeCarrot > 1
  vehicle_navi_available = CS.out.vehicleNaviAvailable
  nav_icon_available = nav_active or vehicle_navi_available

  hdp_use = int(Params().get("HDPuse"))
  hdp_active = cruise_enabled and (hdp_use == 2 or (hdp_use == 1 and nav_active))

  values = {}
  values["SETSPEED"] = (6 if hdp_active else 3 if cruise_enabled else 1) if main_enabled else 0
  values["SETSPEED_HUD"] = (5 if hdp_active else 3 if cruise_enabled else 1) if main_enabled else 0
  if not cruise_enabled and getattr(CS.out, "vCruise", 0) == V_CRUISE_UNSET:
    # Until the driver has set a speed, hud_control carries the limit of the road or the curve. That is no set speed.
    values["SETSPEED"] = values["SETSPEED_HUD"] = 0

  set_speed_in_units = hud_control.setSpeed * (CV.MS_TO_KPH if CS.is_metric else CV.MS_TO_MPH)
  values["vSetDis"] = int(set_speed_in_units + 0.5)

  values["DISTANCE"] = 4 if hdp_active else hud_control.leadDistanceBars
  values["DISTANCE_LEAD"] = 2 if cruise_enabled and lead_visible else 1 if main_enabled and lead_visible else 0
  values["DISTANCE_CAR"] = 3 if hdp_active else 2 if cruise_enabled else 1 if main_enabled else 0
  values["DISTANCE_SPACING"] = 5 if hdp_active else 1 if cruise_enabled else 0

  values["TARGET"] = 1 if lead_visible and cruise_enabled else 0
  values["TARGET_DISTANCE"] = lead_distance

  values["CAR_CIRCLE"] = 2 if hdp_active else 1 if cruise_enabled else 0

  values["NAV_ICON"] = 2 if nav_icon_available and cruise_enabled else 1 if main_enabled and nav_icon_available else 0
  values["HDA_ICON"] = 5 if hdp_active else 2 if cruise_enabled else 1 if main_enabled else 0
  values["LFA_ICON"] = 5 if hdp_active else 2 if lat_active else 1 if lat_enabled else 0
  values["LKA_ICON"] = 4 if lat_active else 3 if lat_enabled else 0
  return values


def _centering_display_active(out, active):
  return (active and out.canValid and not out.canTimeout and out.gearShifter == "drive"
          and not (out.steerFaultTemporary or out.steerFaultPermanent))


def _cluster_curve_fields(angle):
  # The OEM cluster displays one step per three steering-wheel degrees.
  # Right bends encode the first step as magnitude zero plus the direction bit.
  if not math.isfinite(angle):
    return {}
  steps = round(angle / 3)
  if not steps:
    return {}
  return {"LANELINE_CURVATURE": min(abs(steps), 15) - int(steps < 0), "LANELINE_CURVATURE_DIRECTION": int(steps < 0)}


def _camera_lane_positions(camera, now):
  """Map the two observed boundaries onto the cluster's 30-step lane width."""
  lane = _fresh_cluster_rx(camera, "CCNC_0x1B5", 0x1B5, now)
  if not lane:
    return {}
  offsets = {}
  # ccNC uses raw +/-511 for a missing boundary, even with a high quality code.
  for side, sign in (("LEFT", -1), ("RIGHT", 1)):
    distance = sign * lane[f"{side}_POSITION"]
    if lane[f"{side}_QUAL"] in (2, 3) and distance != 0 and not math.isclose(distance, 511 * 0.0039625):
      if not 0 < distance <= 5.0:
        return {}
      offsets[side] = distance
  if len(offsets) == 1:
    # ccNC's nominal half-lane spans 15 steps at 1.7 m. Move only the
    # observed boundary; retain the original position of the other one.
    side, distance = next(iter(offsets.items()))
    return {f"LANELINE_{side}_POSITION": round(15 * distance / 1.7)} if distance <= 3.4 else {}
  width = sum(offsets.values())
  if not 2.4 <= width <= 5.0:
    return {}
  position = round(30 * offsets["LEFT"] / width)
  return {"LANELINE_LEFT_POSITION": position, "LANELINE_RIGHT_POSITION": 30 - position}


def _sorento_lane_curve(CP, camera, now):
  lane = _fresh_cluster_rx(camera, "CCNC_0x1B5", 0x1B5, now)
  if not lane:
    return None
  # Only use measured, high-quality boundaries. The signed encoding saturates
  # at either endpoint on this camera. Opposite bends cannot define one lane.
  curves = [lane[f"{side}_CURVATURE"] for side in ("LEFT", "RIGHT") if lane[f"{side}_QUAL"] == 3
            and -0.032768 < lane[f"{side}_CURVATURE"] < 0.032767]
  if not curves or min(curves) < 0 < max(curves):
    return None
  curvature = sum(curves) / len(curves)  # camera coordinates: positive curves right
  # Reuse the ccNC display scale of 3 steering-wheel degrees per step, using
  # the observed lane radius instead of the wheel angle during a lane change.
  angle = -math.degrees(math.atan(CP.wheelbase * curvature)) * CP.steerRatio
  return _cluster_curve_fields(angle)


def _signalled_lane_side(CS, CC, change):
  state = CS.out
  if (not _centering_display_active(state, CC.latActive) or state.vEgo <= 0 or CS.trailer_connected
      or state.cruiseCancelState or state.stockAeb or state.stockFcw or (state.leftBlinker and state.rightBlinker)
      or CC.hudControl.driverMonitoringAlert or str(CC.hudControl.visualAlert) != "none"):
    return None
  side = {3: "LEFT", 4: "RIGHT"}.get(change)
  if state.leftBlinker or state.rightBlinker:
    indicated = "LEFT" if state.leftBlinker else "RIGHT"
    side = indicated if side in (None, indicated) else None
  if (side == "LEFT" and state.leftBlindspot) or (side == "RIGHT" and state.rightBlindspot):
    return None
  return side


def ev6_lane_camera(CS, CC, change, now):
  camera = getattr(CS, "ev6_lane_camera", None)
  if camera is None:
    return None
  model = getattr(CS, "modelV2", None)
  if (not change and model is not None and model.timestampEof > 0 and 0 <= now - model.timestampEof <= 250_000_000
      and not CS.out.steeringPressed and model.meta.laneChangeState in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing)):
    # Lateral-only assistance can outlast a one-touch indicator. Continue to
    # draw the observed line positions without asserting a cruise/assist icon.
    change = {LaneChangeDirection.left: 3, LaneChangeDirection.right: 4}.get(model.meta.laneChangeDirection.raw, 0)
  return camera if _signalled_lane_side(CS, CC, change) else None


def _sorento_lane_indications(CS, desire, now):
  """Return the target-lane marking and the separate three-lane animation state."""
  md = CS.modelV2
  if (CS.trailer_connected or CS.out.cruiseCancelState or CS.out.steeringPressed or CS.out.stockAeb or CS.out.stockFcw
      or (CS.out.leftBlinker and CS.out.rightBlinker)
      or md is None or md.timestampEof <= 0 or not 0 <= now - md.timestampEof <= 250_000_000):
    return 0, 0
  phase = md.meta.laneChangeState
  side = desire if phase == LaneChangeState.off else md.meta.laneChangeDirection.raw
  if side not in (LaneChangeDirection.left, LaneChangeDirection.right) or (CS.out.leftBlindspot if side == 1 else CS.out.rightBlindspot):
    return 0, 0
  if phase == LaneChangeState.preLaneChange:
    lamp = CS.out.leftBlinker if side == 1 else CS.out.rightBlinker
    return 0, (side if lamp and desire in (0, side + 2) else 0)
  if phase in (LaneChangeState.laneChangeStarting, LaneChangeState.laneChangeFinishing) and desire in (0, side + 2):
    return side, side + 2
  return (side, 0) if phase == LaneChangeState.off else (0, 0)


def _sorento_standby_hud(edits, stock, CS, CC, now):
  """Display only. The HUD can still gate the scene on its own SCC state."""
  out, hud = CS.out, CC.hudControl
  if (CC.enabled or CC.longActive or out.gearShifter != "drive" or not out.canValid or out.canTimeout
      or out.stockAeb or out.stockFcw or out.steerFaultTemporary or out.steerFaultPermanent
      or hud.driverMonitoringAlert or str(hud.visualAlert) != "none" or hud.leftLaneDepart or hud.rightLaneDepart
      or stock["BACKGROUND"] in (4, 6) or stock["FCA_ICON"] or stock["FCA_ALT_ICON"] or stock["FCA_IMAGE"]
      or stock["BCA_LEFT"] or stock["BCA_RIGHT"] or stock["DAW_ICON"] or stock["CAR_CIRCLE"]
      or any(stock[f"ALERTS_{i}"] for i in range(1, 6)) or any(stock[f"SOUNDS_{i}"] for i in range(1, 5))):
    return
  scene = _fresh_cluster_rx(CS.cp_cam, "CCNC_0x162", 0x162, now)
  if not scene or CS.ccnc_0x162 is None or any(v for k, v in scene.items() if k.startswith("FAULT_")):
    return
  # Retain the gray ego marker only. Do not assert an active HDA/ACC icon,
  # set speed, following gap, target lock or green centering to unlock a HUD.
  edits["CAR_CIRCLE"] = 1
  if (stock["LANELINE_LEFT_POSITION"] == stock["LANELINE_RIGHT_POSITION"] == 15
      and not (out.leftBlinker or out.rightBlinker or out.leftBlindspot or out.rightBlindspot)
      and stock["LANELINE_LEFT"] in (0, 2) and stock["LANELINE_RIGHT"] in (0, 2)):
    positions = _camera_lane_positions(CS.cp_cam, now)
    if len(positions) == 2:
      edits.update(positions)


def _sorento_hud_edits(stock, values, CS, CC, hud, target_lane, change, lane_curve, centering, now):
  # Overlay the existing cruise presentation on the stock wire image.
  edits = {key: values[key] for key in ("SETSPEED", "SETSPEED_HUD", "vSetDis", "DISTANCE",
                                       "DISTANCE_CAR", "DISTANCE_SPACING")}
  for key in ("HDA_ICON", "LFA_ICON", "CAR_CIRCLE"):
    if not stock[key]:
      edits[key] = values[key]
  if values["HDA_ICON"] == 5:
    edits.update(HDA_ICON=5, LFA_ICON=values["LFA_ICON"], CAR_CIRCLE=2)

  # A map feed, road class or phone route cannot establish NSCC readiness.
  # The Sorento's live wire image already carries the authoritative NAV_ICON.
  if not stock["LKA_ICON"]:
    edits["LKA_ICON"] = values["LKA_ICON"]
  if not stock["TARGET"] and values["TARGET"]:
    edits.update(TARGET=values["TARGET"], TARGET_DISTANCE=values["TARGET_DISTANCE"])
  if not stock["DISTANCE_LEAD"] and values["DISTANCE_LEAD"]:
    edits["DISTANCE_LEAD"] = values["DISTANCE_LEAD"]

  if (CS.out.stockFcw or CS.out.stockAeb or str(hud.visualAlert) == "fcw"
      or stock["ALERTS_2"] in (7, 8, 9, 10, 14, 21)):  # OEM collision / immediate takeover
    edits["BACKGROUND"] = 6
  elif stock["BACKGROUND"] == 0:
    edits["BACKGROUND"] = _select_cluster_background(CC.enabled, CC.latActive, False, 0)

  md = CS.modelV2
  if (centering and not CS.out.steeringPressed and not stock["CENTERLINE"]
      and edits.get("BACKGROUND", stock["BACKGROUND"]) not in (4, 6)
      and not (stock["FCA_ICON"] or stock["FCA_ALT_ICON"] or stock["FCA_IMAGE"])
      and hud.leftLaneVisible and hud.rightLaneVisible and md is not None and md.timestampEof > 0
      and 0 <= now - md.timestampEof <= 250_000_000 and len(md.laneLineProbs) == 4
      and all(0.5 <= md.laneLineProbs[i] <= 1 for i in (1, 2))):
    edits["CENTERLINE"] = 1
  if lane_curve and not (stock["LANELINE_CURVATURE"] or stock["LANELINE_CURVATURE_DIRECTION"]):
    edits.update(lane_curve)
  if target_lane and not (stock["LANE_LEFT"] or stock["LANE_RIGHT"]):
    edits.update(LANE_LEFT=int(target_lane == 1), LANE_RIGHT=int(target_lane == 2))
  if (change in (1, 2) and CS.adrv_0x1ea is None and str(hud.visualAlert) == "none" and not hud.driverMonitoringAlert and stock["BACKGROUND"] not in (4, 6)
      and not (stock["BCA_LEFT"] or stock["BCA_RIGHT"] or stock["FCA_ICON"] or stock["FCA_ALT_ICON"] or stock["FCA_IMAGE"])
      and not any(stock[f"ALERTS_{i}"] for i in range(1, 6)) and not any(stock[f"SOUNDS_{i}"] for i in range(1, 5))):
    edits["ALERTS_3"] = 18  # OEM "Check surroundings" on clusters without the three-lane frame
  for side, blinker, blind, departing in (("LEFT", CS.out.leftBlinker, CS.out.leftBlindspot, hud.leftLaneDepart),
                                          ("RIGHT", CS.out.rightBlinker, CS.out.rightBlindspot, hud.rightLaneDepart)):
    if not stock[f"BCA_{side}"] and oem_bsd_indicator(getattr(CS, "cp_bsm", None), now, side):
      edits[f"BCA_{side}"] = 1  # Occupancy waves only. The vehicle owns collision warnings and sounds.
    if blinker and not stock[f"LCA_{side}_ARROW"]:
      edits[f"LCA_{side}_ARROW"] = 1
    if CC.latActive and (departing or blind) and stock[f"LANELINE_{side}"] in (0, 1, 2, 6):
      edits[f"LANELINE_{side}"] = 4
    elif centering and stock[f"LANELINE_{side}"] in (0, 1):
      edits[f"LANELINE_{side}"] = 2  # white centering guide on this cluster
  # The ccNC arrows next to the ego car and lane positions share the HUD
  # frame. Some Sorentos never supply a separate three-lane display frame.
  side = _signalled_lane_side(CS, CC, change)
  if (side and stock["BACKGROUND"] not in (4, 6)
      and not (stock["FCA_ICON"] or stock["FCA_ALT_ICON"] or stock["FCA_IMAGE"] or stock["BCA_LEFT"] or stock["BCA_RIGHT"])
      and not any(stock[f"ALERTS_{i}"] for i in range(1, 6))):
    arrow = f"LCA_{side}_ARROW"
    if not stock[arrow]:
      edits[arrow] = 2
    if stock["LANELINE_LEFT_POSITION"] == stock["LANELINE_RIGHT_POSITION"] == 15:
      edits.update(_camera_lane_positions(CS.cp_cam, now))
    for edge, visible, departing, blind in (("LEFT", hud.leftLaneVisible, hud.leftLaneDepart, CS.out.leftBlindspot),
                                           ("RIGHT", hud.rightLaneVisible, hud.rightLaneDepart, CS.out.rightBlindspot)):
      line = f"LANELINE_{edge}"
      if visible and not (departing or blind) and edits.get(line, stock[line]) == 2:
        edits[line] = 6
  if hud.driverMonitoringAlert:
    warnings = stock.copy()
    _apply_driver_monitoring_alert(warnings, hud, stock)
    for key in ("ALERTS_2", "SOUNDS_2"):
      if warnings[key] != stock[key]:
        edits[key] = warnings[key]
  return edits


def create_alt2_adas_button_request(packer, CAN, frame, CC, CS, stopping, *, keep_stock_scc_main=False):
  # This is a button request for Panda, not a replacement vehicle frame.
  # Panda overlays it on fresh 0x10B input, retaining all unknown fields,
  # the received counter, and the vehicle's original transmission cadence.
  source = CS.cruise_buttons_alt2
  lfa_button = 0
  cruise_button = 0
  driver_pressed = source["LFA_BTN"] != 0 or source["CRUISE_BUTTONS"] != 0
  if not driver_pressed:
    lfa_off = CS.lfahda_cluster is not None and CS.lfahda_cluster["HDA_LFA_SymSta"] == 0
    if lfa_off and 0 < frame % 200 < 12:
      lfa_button = 1

    if (CC.enabled or keep_stock_scc_main) and not longitudinal_interlock_active(CS) and not lfa_button:
      # Leave a release interval after the LFA pulse before requesting SCC.
      scc_pulse = 20 < frame % 200 <= 26 and CS.out.vEgo > 3.
      if not CS.MainMode_ACC:
        cruise_button = 8 if scc_pulse else 0
      elif CC.enabled and CS.ACCMode in (0, 4):
        cruise_button = 2 if scc_pulse else 0
      elif CC.enabled and CS.scc_control is not None and CS.scc_control["InfoDisplay"] == 4 and not stopping:
        cruise_button = 2 if 10 < frame % 30 <= 16 else 0
      # Do not toggle MAIN merely because HDA is off: SCC is already active.

  address, data, bus = packer.make_can_msg("CRUISE_BUTTONS_ALT2", CAN.CAM,
                                          {"LFA_BTN": lfa_button, "CRUISE_BUTTONS": cruise_button})
  # The sparse receive DBC intentionally leaves the integrity fields unnamed.
  data = bytearray(data)
  data[:2] = hkg_can_fd_checksum(address, None, data).to_bytes(2, "little")
  return address, bytes(data), bus


def added_paddle_frame(buttons):
  """A paddle press that the steering wheel did not send.

  KIA_EV9 0000011a--0f4cade7c4: something on the car's bus slips 0000002800000000 in between the wheel's own frames,
  every 0.2 s. It has no checksum and no counter. Taken as the driver's paddle it drops SCC for a moment each time.
  """
  return ((buttons.get("LEFT_PADDLE", 0) == 1 or buttons.get("RIGHT_PADDLE", 0) == 1)
          and buttons.get("_CHECKSUM") == 0 and buttons.get("COUNTER") == 0)


def new_ccnc_buttons(CS, now_nanos):
  # Forward a validated physical button sample once. The bus-2 TX echo is not an input.
  stamp = CS.cp.ts_nanos.get(CS.cruise_btns_msg_canfd, {}).get("COUNTER", 0)
  if stamp <= CS.last_ccnc_buttons_forwarded_ns or not 0 <= now_nanos - stamp <= 40_000_000:
    return False
  CS.last_ccnc_buttons_forwarded_ns = stamp
  return not added_paddle_frame(CS.cruise_buttons_msg)


# From andy741217/opendbc e833d17b2 (hda-freeway): recorded in a car with a working navigation on a freeway, 41649a0940000100
HDA_INFO_FREEWAY = {"LinkClass": 1, "Frwinfo": 0, "SpeedUnit": 1, "SPEED_LIMIT": 100, "CountryCode": 410, "MapSource": 1,
                    "TollExist": 0, "TunnelExist": 1, "NEW_SIGNAL_6": 0x000100}


def create_ccnc_messages(CP, packer, CAN, frame, CC, CS, hud_control,
                         disp_angle, left_lane_warning, right_lane_warning,
                         enable_corner_radar, stopping, canfd_debug, paddle_mode, hud_lateral=None, now_nanos=0, show_stock_signs=True,
                         corners=None, changing=0, sorento_hud_three_lane=False, hda_freeway=False, assist=0, nav_lamp=0):
  # nav_lamp: the ccNC clusters light NAV by NAV_ICON of the HUD frame, NSCCOper alone leaves it dark there. 1 grey, 2 green.
  ret = []
  interlock_active = longitudinal_interlock_active(CS)

  md = CS.modelV2
  if not hasattr(create_ccnc_messages, '_lane_line_check') or frame % 100 == 0:
    create_ccnc_messages._lane_line_check = Params().get_int("LaneLineCheck")
  lane_line_check = create_ccnc_messages._lane_line_check
  desire, _ = _get_desire_and_lane_changing(md)

  if CP.flags & HyundaiFlags.CAMERA_SCC:
    # The camera's SCC output is replaced only with openpilot longitudinal control.
    # Keep its MAIN available for OEM display objects independently of engagement.
    keep_stock_scc_main = (
      getattr(CP, "openpilotLongitudinalControl", False) and enable_corner_radar > 0
      and CS.scc_control is not None and CS.lfahda_cluster is not None
      and CS.out.canValid and CS.out.gearShifter == "drive"
      and math.isfinite(CS.out.vEgo) and CS.out.vEgo > 3. and not CS.out.brakePressed and not interlock_active
    )
    HDA_CntrlModSta = 0
    HDA_LFA_SymSta = 0
    if CS.lfahda_cluster is not None:
      HDA_CntrlModSta = CS.lfahda_cluster["HDA_CntrlModSta"]
      HDA_LFA_SymSta = CS.lfahda_cluster["HDA_LFA_SymSta"]

    if getattr(CS, "cruise_buttons_alt2", None) is not None:
      if frame % 2 == 0:
        ret.append(create_alt2_adas_button_request(packer, CAN, frame, CC, CS, stopping,
                                                  keep_stock_scc_main=keep_stock_scc_main))
    elif CS.cruise_buttons_msg is not None and now_nanos is not None and new_ccnc_buttons(CS, now_nanos):
      values = copy.copy(CS.cruise_buttons_msg)
      # Keep the physical long press on ECAN for CarState, but don't forward it to CAM.
      values["NORMAL_CRUISE_MAIN_BTN"] = 0

      driver_pressed = (CS.cruise_buttons_msg["LFA_BTN"] != 0 or CS.cruise_buttons_msg["CRUISE_BUTTONS"] != 0
                        or CS.cruise_buttons_msg.get("ADAPTIVE_CRUISE_MAIN_BTN", 0) != 0
                        or CS.cruise_buttons_msg.get("NORMAL_CRUISE_MAIN_BTN", 0) != 0)
      if (keep_stock_scc_main and not CC.enabled and not CS.MainMode_ACC and not driver_pressed
          and 10 < frame % 200 <= 16):
        values["ADAPTIVE_CRUISE_MAIN_BTN"] = 1

      if not driver_pressed and HDA_LFA_SymSta == 0 and 0 < frame % 200 < 12:
        values["LFA_BTN"] = 1

      if CC.enabled and not interlock_active and not driver_pressed:
        if not CS.MainMode_ACC:
          if 10 < frame % 200 <= 16 and CS.out.vEgo > 3.:
            values["ADAPTIVE_CRUISE_MAIN_BTN"] = 1
        elif CS.ACCMode in [0, 4]:
          if 10 < frame % 200 <= 16 and CS.out.vEgo > 3.:
            values["CRUISE_BUTTONS"] = 2
        elif CS.scc_control is not None and CS.scc_control["InfoDisplay"] == 4:
          if 10 < frame % 30 <= 16 and not stopping:
            values["CRUISE_BUTTONS"] = 2
        else:
          if CS.adrv_0x1ea is not None and CS.adrv_0x1ea["HDA_MODE2"] == 0: # if corner radar is disabled, send main btn
            if 10 < frame % 1000 <= 16 and CS.out.vEgo > 3:
              values["ADAPTIVE_CRUISE_MAIN_BTN"] = 1

      ret.append(packer.make_can_msg(CS.cruise_btns_msg_canfd, CAN.CAM, values))

    cluster_display = has_hda2_cluster(CP)
    ioniq_display = cluster_display and CP.carFingerprint != CAR.KIA_EV6
    sorento_display = getattr(CP, "carFingerprint", None) == CAR.KIA_SORENTO_2024
    # --- 0x161/0x200/0x1ea/0x162 (frame%5) ---
    if frame % 5 == 0:
      lat_active = CC.latActive
      scene_slots = getattr(CS, "cluster_scene_slots", None)
      scene_parser = getattr(CS, "cp_cam", None) if scene_slots else None
      stock_neighbors = _fresh_cluster_rx(scene_parser, "ADRV_0x1ea", 0x1ea, now_nanos) if scene_slots else None

      ev9_display = ev9_camera_cluster(CP)
      guarded_scene = sorento_display or ev9_display
      camera = getattr(CS, "cp_cam", None) if guarded_scene and CS.out.canValid and not CS.out.canTimeout else None
      cluster_camera = getattr(CS, "cp_cam", None) if cluster_display and CS.out.canValid and not CS.out.canTimeout else None
      lane_stock = _fresh_cluster_rx(cluster_camera, "ADRV_0x161", 0x161, now_nanos)
      scene_stock = _fresh_cluster_rx(cluster_camera, "CCNC_0x162", 0x162, now_nanos)
      sorento_hud = _fresh_cluster_rx(camera, "ADRV_0x161", 0x161, now_nanos)
      target_lane, sorento_change = 0, 0
      centering = (sorento_display or cluster_display) and _centering_display_active(CS.out, CC.latActive)
      lane_curve = _cluster_curve_fields(CS.out.steeringAngleDeg) if centering else None
      if camera is not None and centering and CS.out.vEgo > 0:
        target_lane, sorento_change = _sorento_lane_indications(CS, desire, now_nanos)
        if not lane_curve:
          lane_curve = _sorento_lane_curve(CP, camera, now_nanos)
      radar = getattr(CS, "radarState", None)
      if guarded_scene and not _fresh_display_radar(radar, now_nanos):
        radar = None
      if ev9_display:
        ret.extend(create_ev9_hud(packer, CS, CAN, CC, now_nanos, nav_lamp))
      elif sorento_hud and CS.adrv_0x161 is not None:
        cruise = _cluster_cruise_display(CS, CC, hud_control, _display_lead(radar))
        edits = _sorento_hud_edits(sorento_hud, cruise, CS, CC, hud_control, target_lane, sorento_change, lane_curve, centering, now_nanos)
        if nav_lamp and not sorento_hud["NAV_ICON"]:
          edits["NAV_ICON"] = nav_lamp
        if assist and CS.adrv_0x1ea is None:
          # Without the three-lane frame there is no HDA_MODE2: use the icon of each side in this frame.
          for side, blind in (("LEFT", CS.out.leftBlindspot), ("RIGHT", CS.out.rightBlindspot)):
            if not sorento_hud[f"LCA_{side}_ICON"]:
              edits[f"LCA_{side}_ICON"] = 1 if blind else assist
        if sorento_hud_three_lane and CP.openpilotLongitudinalControl:
          _sorento_standby_hud(edits, sorento_hud, CS, CC, now_nanos)
        ret.append(_patch_cluster_frame(packer, CAN.ECAN, camera, "ADRV_0x161", 0x161, sorento_hud, edits))
      elif (not sorento_display and CS.adrv_0x161 is not None and
            (not ioniq_display or lane_stock)):
        values = copy.copy(CS.adrv_0x161)
        rx_counter = values.pop("COUNTER", None)
        values.update(_cluster_cruise_display(CS, CC, hud_control, _display_lead(radar)))
        values["NAV_ICON"] = max(values["NAV_ICON"], nav_lamp)
        values["BACKGROUND"] = _select_cluster_background(
          CC.enabled, lat_active, CS.paddle_button_prev > 0, paddle_mode, turning=desire in (1, 2),
        )
        values["CENTERLINE"] = 1 if HDA_CntrlModSta > 0 else 0
        stock = _fresh_cluster_rx(getattr(CS, "cp_cam", None), "ADRV_0x161", 0x161) if cluster_display else {}
        if not (cluster_display and stock):
          values["FCA_ALT_ICON"] = 0

          if values["ALERTS_2"] in [1, 2, 5, 6, 10, 21, 22]:
            values["ALERTS_2"] = 0
            values["DAW_ICON"] = 0

          if values["ALERTS_1"] == 0: # alerts가 있으면 사운드도 같이 나옴
            values["SOUNDS_1"] = 0
            values["SOUNDS_2"] = 0
            values["SOUNDS_4"] = 0

          if values["ALERTS_3"] in [3, 4, 11, 12, 13, 14, 17, 19, 20, 26, 27, 28, 7, 8, 9, 10]: # hide gap distance msg.(11,12,13,14), lanechange(19,20,27, 28)
            values["ALERTS_3"] = 0
            values["SOUNDS_3"] = 0

          if values["ALERTS_5"] in [1, 2, 3, 4, 5]:
            values["ALERTS_5"] = 0

          if values["ALERTS_5"] in [11] and CS.softHoldActive == 0:
            values["ALERTS_5"] = 0

          # curvature 표시(0x161쪽 기존 로직 유지)
          _suppress_trailer_mode_warning(values, CS)

        if cluster_display:
          if not (stock and 0 <= now_nanos - CS.cp_cam.ts_nanos["ADRV_0x161"]["COUNTER"] <= 150_000_000):
            values.update(LANELINE_CURVATURE=0, LANELINE_CURVATURE_DIRECTION=0)
          elif lane_curve and not (stock["LANELINE_CURVATURE"] or stock["LANELINE_CURVATURE_DIRECTION"]):
            values.update(lane_curve)
        else:
          _apply_cluster_lane_lines(values, CS, lat_active, 0)

        trailer_lane_change_blocked = CS.trailer_connected
        if trailer_lane_change_blocked:
          values["LANELINE_LEFT"] = 2 if hud_control.leftLaneVisible else 0
          values["LANELINE_RIGHT"] = 2 if hud_control.rightLaneVisible else 0
        else:
          lane_color = 6 if md is not None and md.meta.laneChangeAvailableLeft else 2
          if cluster_display:
            lane_color = 6 if lat_active else 2
            if CS.adrv_0x161["LANELINE_LEFT"] == 4:
              lane_color = 4
          if lane_line_check >= 1:
            lane_line_warn_left = CS.out.leftLaneLine % 10 not in (0, 5)
          else:
            lane_line_warn_left = CS.out.leftLaneLine // 10 == 2
          lane_color = 4 if lane_line_warn_left or CS.out.leftBlindspot else lane_color
          if hud_control.leftLaneDepart:
            values["LANELINE_LEFT"] = 4 if (frame // 50) % 2 == 0 else 1
          else:
            values["LANELINE_LEFT"] = lane_color if hud_control.leftLaneVisible else 0

          lane_color = 6 if md is not None and md.meta.laneChangeAvailableRight else 2
          if cluster_display:
            lane_color = 6 if lat_active else 2
            if CS.adrv_0x161["LANELINE_RIGHT"] == 4:
              lane_color = 4
          if lane_line_check >= 1:
            lane_line_warn_right = CS.out.rightLaneLine % 10 not in (0, 5)
          else:
            lane_line_warn_right = CS.out.rightLaneLine // 10 == 2
          lane_color = 4 if lane_line_warn_right or CS.out.rightBlindspot else lane_color
          if hud_control.rightLaneDepart:
            values["LANELINE_RIGHT"] = 4 if (frame // 50) % 2 == 0 else 1
          else:
            values["LANELINE_RIGHT"] = lane_color if hud_control.rightLaneVisible else 0

        values["LCA_LEFT_ARROW"] = 2 if CS.out.leftBlinker else 0
        values["LCA_RIGHT_ARROW"] = 2 if CS.out.rightBlinker else 0

        if trailer_lane_change_blocked:
          values["LCA_LEFT_ICON"] = 1 if lat_active else 0
          values["LCA_RIGHT_ICON"] = 1 if lat_active else 0
        else:
          values["LCA_LEFT_ICON"] = (1 if CS.out.leftBlindspot else 2) if lat_active else 0
          values["LCA_RIGHT_ICON"] = (1 if CS.out.rightBlindspot else 2) if lat_active else 0

        values["LANE_LEFT"] = 0 if trailer_lane_change_blocked else 1 if desire in (1, 3) else 0
        values["LANE_RIGHT"] = 0 if trailer_lane_change_blocked else 1 if desire in (2, 4) else 0

        if cluster_display:
          # Preserve the OEM icon state, including standby and cancellation.
          _white_observed_lanes(values, lane_stock, CS, hud_control, now_nanos)
          values["NAV_ICON"] = lane_stock.get("NAV_ICON", 0) or (nav_lamp if ioniq_display else 0)
          for key in ("LCA_LEFT_ICON", "LCA_RIGHT_ICON", "LCA_LEFT_ARROW", "LCA_RIGHT_ARROW"):
            values[key] = stock.get(key, 0)
        _apply_driver_monitoring_alert(values, hud_control, CS.adrv_0x161)
        if ioniq_display:
          edits = {k: v for k, v in values.items() if lane_stock[k] != v}
          ret.append(_patch_cluster_frame(packer, CAN.ECAN, cluster_camera, "ADRV_0x161", 0x161, lane_stock, edits))
        else:
          ret.append(packer.make_can_msg("ADRV_0x161", CAN.ECAN, values, rx_counter=rx_counter))

      if CS.adrv_0x200 is not None:
        values = copy.copy(CS.adrv_0x200)
        rx_counter = values.pop("COUNTER", None)
        values["TauGapSet"] = hud_control.leadDistanceBars
        ret.append(packer.make_can_msg("ADRV_0x200", CAN.ECAN, values, rx_counter = rx_counter))

      if CS.adrv_0x1ea is not None:
        # blinker hold: the confirmed lane change until the body is across (see _blink_hold_side)
        hold_desire = 0 if getattr(CS.out, "cruiseCancelState", False) else desire
        hold = _blink_hold_side(md, hold_desire, create_ccnc_messages.__dict__.setdefault("_blink_hold", {}))
        external_hold = getattr(hud_control, "physicalBlinkerHold", 0)
        if external_hold in (1, 2, 3):
          hold = {1:0, 2:3, 3:4}[external_hold]
        if sorento_display:
          ret.extend(_ev6_three_lane_message(packer, CAN.ECAN, camera, now_nanos, None, hold=hold, camera=True,
                                             changing=sorento_change, show_check=True, lane_curve=lane_curve, scene_slots=scene_slots,
                                             assist=assist))
        elif cluster_display:
          ret.extend(_ev6_three_lane_message(packer, CAN.ECAN, cluster_camera, now_nanos,
                                             corners if enable_corner_radar > 0 else None, hold=hold, camera=True, changing=changing,
                                             lane_curve=lane_curve, scene_slots=scene_slots, lane_camera=ev6_lane_camera(CS, CC, changing, now_nanos), assist=assist))
        else:
          values = copy.copy(CS.adrv_0x1ea)
          rx_counter = values.pop("COUNTER", None)
          values['LEFT_BLINK_HOLD'] = 1 if hold == 3 else 0
          values['RIGHT_BLINK_HOLD'] = 1 if hold == 4 else 0
          if assist and not values["HDA_MODE2"] and not values["AUTOLANECHANGE_MSG"]:
            values["HDA_MODE2"] = assist
          if ev9_display:
            # Preserve the existing physical lamp hold above, independent of the display.
            source = _fresh_cluster_rx(camera, "ADRV_0x1ea", 0x1ea, now_nanos)
            if not source:
              values["LANE_CHANGING"] = 0
            elif not source["LANE_CHANGING"]:
              values["LANE_CHANGING"] = _ev9_animation(CS, CC, now_nanos, sorento_hud)
            if (source and _centering_display_active(CS.out, lat_active)
                and not (source["LANELINE_CURVATURE"] or source["LANELINE_CURVATURE_DIRECTION"])):
              values.update(_cluster_curve_fields(CS.out.steeringAngleDeg))
          else:
            _apply_cluster_lane_lines(values, CS, lat_active, desire)
          _normalize_cluster_corner_objects(values)
          if scene_slots:
            _fill_cluster_scene(values, stock_neighbors, scene_slots, ccnc=False,
                                other_stock=_fresh_cluster_rx(scene_parser, "CCNC_0x162", 0x162, now_nanos))
          ret.append(packer.make_can_msg("ADRV_0x1ea", CAN.ECAN, values, rx_counter=rx_counter))

      if guarded_scene:
        stock = _fresh_cluster_rx(camera, "CCNC_0x162", 0x162, now_nanos)
        if stock and CS.ccnc_0x162 is not None:
          edits = {}
          if not stock["FF_DETECT"] and not stock["FF_DETECT_ALT"] and _display_lead(radar) is not None:
            edits.update(FF_DETECT=0, FF_DISTANCE=stock["FF_DISTANCE"], FF_LATERAL=stock["FF_LATERAL"])
            _apply_ccnc_lead(edits, radar, CC.enabled, md, hud_lateral, use_box=True)
          neighbors = ev6_cluster_corners(camera, now_nanos) if enable_corner_radar > 0 else {}
          _add_front_neighbors(neighbors, radar, now_nanos)
          for side in ("LF", "RF", "LR", "RR"):
            if not stock[f"{side}_DETECT"] and neighbors.get(f"{side}_DETECT"):
              edits[f"{side}_DETECT"] = 1  # Neutral box; ADRV and ccNC use different class codes.
              for field in ("DISTANCE", "LATERAL"):
                key = f"{side}_DETECT_{field}"
                edits[key] = neighbors[key]
          _fill_cluster_scene(edits, stock, scene_slots, ccnc=True, other_stock=stock_neighbors)
          if scene_slots is not None:
            edits.update(_second_lead({**stock, **edits}, stock, radar, md, now_nanos))
          if not show_stock_signs:
            edits.update(SIGNS=0, SPEEDLIMIT=0, SPEEDLIMIT_FLASH=0, SPEEDLIMIT_WEATHER=0)
          elif sorento_display and not (stock["SPEEDLIMIT"] or stock["SPEEDLIMIT_FLASH"] or stock["SPEEDLIMIT_WEATHER"]) and CS.is_metric:
            limit = getattr(CS, "cluster_road_limit_kph", 0)
            if 1 <= limit <= 200:
              edits.update(SPEEDLIMIT=limit, SPEEDLIMIT_FLASH=2)
          if (left_lane_warning and not CS.out.leftBlinker) or (right_lane_warning and not CS.out.rightBlinker):
            edits["VIBRATE"] = 1
          ret.append(_patch_cluster_frame(packer, CAN.ECAN, camera, "CCNC_0x162", 0x162, stock, edits))
      elif (CS.ccnc_0x162 is not None and
            (not ioniq_display or scene_stock)):
        values = copy.copy(CS.ccnc_0x162)
        # Seed once from RX; the packer owns the per-message TX counter after that.
        # RX-paced Panda forwarding replaces it with the original RX counter.
        rx_counter = values.pop("COUNTER", None)

        if not cluster_display:
          _normalize_cluster_corner_objects(values, ccnc=True)
          _convert_ccnc_front_box_to_car(values)
        radar = getattr(CS, "radarState", None)
        if cluster_display:
          parser = getattr(CS, "cp_cam", None)
          stock = _fresh_cluster_rx(parser, "CCNC_0x162", 0x162)
          fresh_stock = bool(stock and 0 <= now_nanos - parser.ts_nanos["CCNC_0x162"]["COUNTER"] <= 150_000_000)
          if not fresh_stock:
            for key in ("FF_DETECT", "FF_DISTANCE", "FF_LATERAL", "FF_DETECT_ALT", "FF_DISTANCE_ALT", "FF_LATERAL_ALT",
                        "SIGNS", "SPEEDLIMIT", "SPEEDLIMIT_FLASH", "SPEEDLIMIT_WEATHER"):
              values[key] = 0
          for side in ("LF", "RF", "LR", "RR"):
            if not fresh_stock or not values[f"{side}_DETECT"] or values[f"{side}_DETECT_DISTANCE"] <= 0:
              values.update({f"{side}_DETECT": 0, f"{side}_DETECT_DISTANCE": 0, f"{side}_DETECT_LATERAL": 0})
          if enable_corner_radar > 0:
            neighbors = {}
            if parser and 0 <= now_nanos - parser.ts_nanos.get("ADRV_0x1ea", {}).get("COUNTER", 0) <= 150_000_000:
              neighbors.update(ev6_cluster_corners(parser))
            _add_front_neighbors(neighbors, radar, now_nanos)
            if corners is not None:
              corners.fill(neighbors, now_nanos)
            _add_ev6_vision_neighbor(neighbors, md, now_nanos)
            for side in ("LF", "RF", "LR", "RR"):
              if not values[f"{side}_DETECT"] and neighbors.get(f"{side}_DETECT"):
                values[f"{side}_DETECT"] = 1  # CCNC grey box, class unknown
                for field in ("DISTANCE", "LATERAL"):
                  key = f"{side}_DETECT_{field}"
                  values[key] = neighbors[key]
          if not _fresh_display_radar(radar, now_nanos):
            radar = None
          if not values["FF_DETECT_ALT"]:
            if not (fresh_stock and values["FF_DETECT"] and 0 < values["FF_DISTANCE"] <= 204.5):
              _apply_ccnc_lead(values, radar, CC.enabled, md, hud_lateral, use_box=True)
            _add_ev6_vision_neighbor(values, md, now_nanos, center=True)
        else:
          _apply_ccnc_lead(values, radar, CC.enabled, md, hud_lateral)

        if scene_slots:
          _fill_cluster_scene(values, _fresh_cluster_rx(scene_parser, "CCNC_0x162", 0x162, now_nanos), scene_slots,
                              ccnc=True, other_stock=stock_neighbors)
        if scene_slots is not None:
          values.update(_second_lead(values, _fresh_cluster_rx(getattr(CS, "cp_cam", None), "CCNC_0x162", 0x162, now_nanos), radar, md, now_nanos))

        if (left_lane_warning and not CS.out.leftBlinker) or (right_lane_warning and not CS.out.rightBlinker):
          values["VIBRATE"] = 1

        if not cluster_display:
          _hide_replaced_adas_service_warning(values)
          if canfd_debug > 0:
            values["FAULT_LSS"] = 0
            values["FAULT_DAS"] = 0

        parser = getattr(CS, "cp_cam", None)
        stock = _fresh_cluster_rx(parser, "CCNC_0x162", 0x162) if show_stock_signs else {}
        fresh_signs = stock and 0 <= now_nanos - parser.ts_nanos["CCNC_0x162"]["COUNTER"] <= 150_000_000
        for key in ("SIGNS", "SPEEDLIMIT", "SPEEDLIMIT_FLASH", "SPEEDLIMIT_WEATHER"):
          values[key] = stock.get(key, 0) if fresh_signs else 0
        if ioniq_display:
          edits = {k: v for k, v in values.items() if scene_stock[k] != v}
          ret.append(_patch_cluster_frame(packer, CAN.ECAN, cluster_camera, "CCNC_0x162", 0x162, scene_stock, edits))
        else:
          ret.append(packer.make_can_msg("CCNC_0x162", CAN.ECAN, values, rx_counter=rx_counter))

    # 0x4B9 is the navigation's road segment and 0x4A3 its road state, both to the ADAS ECU only. It offers HDA on a freeway.
    freeway = hda_freeway and CC.enabled and CS.out.canValid and str(CS.out.gearShifter) == "drive" and not interlock_active
    if (enable_corner_radar > 0 or hda_freeway) and (HDA_CntrlModSta == 0 or (hda_freeway and not freeway)):
      if frame % 500 in (10, 20, 30):
        # road class and form of way: 1 and 1 is a freeway, 2 and 2 what the corner radars were started with before
        values = dict(zip((f"BYTE_{i}" for i in range(1, 9)), (0, 0, 0x80, 0x89 if freeway else 0x8A, 0x31 if freeway else 0x32, 0x30, 1, 0), strict=True))
        ret.append(packer.make_can_msg("NEW_MSG_4B9", CAN.CAM, values))
      elif frame % 500 in (40, 50, 60):
        ret.append(packer.make_can_msg("NEW_MSG_4B9", CAN.CAM, {f"BYTE_{i}": 0xFF for i in range(1, 9)}))
    # Panda drops the car's own 0x4A3 towards the ECU while ours comes, and passes it on again when we stop.
    if freeway and frame % 20 == 0 and CS.hda_info_4a3 is not None:
      values = {**CS.hda_info_4a3, "LinkClass": 1}
      if CS.hda_info_4a3["CountryCode"] in (0, 1023) or CS.hda_info_4a3["LinkClass"] == 7:
        values.update(HDA_INFO_FREEWAY)  # navigation without a map of this country: nothing or all fields invalid
      ret.append(packer.make_can_msg("HDA_INFO_4A3", CAN.CAM, values))

  return ret
