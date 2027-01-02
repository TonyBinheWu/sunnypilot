#!/usr/bin/env python3
import json
import os
import time
import threading

import openpilot.cereal.messaging as messaging

from openpilot.cereal import car, log

from openpilot.common.driving_planner import selected_sunny_mode
from openpilot.common.params import Params, UnknownKeyName
from openpilot.common.realtime import config_realtime_process, Priority, Ratekeeper
from openpilot.common.runtime_diagnostics import RuntimeDiagnostics
from opendbc.can.native import BACKEND as CAN_BACKEND
from openpilot.common.swaglog import cloudlog, ForwardingHandler

from opendbc.car import DT_CTRL, structs
from opendbc.car.can_definitions import CanData, CanRecvCallable, CanSendCallable
from opendbc.car.carlog import carlog
from opendbc.car.fw_versions import ObdCallback
from opendbc.car.car_helpers import get_car
from opendbc.car.hyundai.cluster_indicators import executing_indicators, sorento_road_limit_kph, NavLamp
from opendbc.car.hyundai.cluster_radar import EV6DisplayCorner180
from opendbc.car.hyundai.values import CAR as HYUNDAI, HyundaiFlags, kia_hda2_rear_objects
from opendbc.car.interfaces import CarInterfaceBase
from openpilot.selfdrive.pandad import can_capnp_to_list, can_list_to_can_capnp
from openpilot.selfdrive.car import battery_level
from openpilot.selfdrive.car.body_control import BodyControl
from openpilot.selfdrive.car.body_state import BodyState
from openpilot.selfdrive.car.alternative_experience import get_alternative_experience
from openpilot.selfdrive.car.card_diagnostics import should_log_card_diagnostics
from openpilot.selfdrive.car.cruise import VCruiseCarrot, VCruiseHelper
from openpilot.selfdrive.car.car_specific import MockCarState
from openpilot.selfdrive.car.openpilot_toggle import CruiseMainOpenpilotToggle
from openpilot.selfdrive.car.tesla_turn_signals import TeslaTurnSignals
from openpilot.selfdrive.car.voice_indicator import NativeVoiceIndicator, native_indicator
from openpilot.selfdrive.car.tesla_lane_signals import TeslaLaneSignals
from openpilot.selfdrive.car.hyundai_spas import SpasSignals
from openpilot.selfdrive.car.cluster_icon_test import ClusterIconTest
from openpilot.selfdrive.car.cluster_turn import ClusterTurn
from openpilot.selfdrive.car.park_probe import ParkProbe
from openpilot.selfdrive.car.park_move import ParkMove
from openpilot.selfdrive.car.park_steer import ParkSteer
from openpilot.selfdrive.car import kia_cluster_scene
from openpilot.selfdrive.controls.lib.lateral_readiness import LateralStartupGate
from openpilot.selfdrive.controls.lib.desire_lib.tesla_turn import turn_signal_context
from openpilot.selfdrive.carrot.xiaoge.xiaoge_vision import (
  XiaogeVisionResult,
  apply_xiaoge_vision_result,
  parse_xiaoge_vision_payload,
  xiaoge_blindspot_vision,
)

REPLAY = "REPLAY" in os.environ
XIAOGE_LANE_ERROR_LOG_INTERVAL_NS = 5_000_000_000
XIAOGE_SOURCE_HEARTBEAT_NS = 1_000_000_000

EventName = log.OnroadEvent.EventName
ButtonType = car.CarState.ButtonEvent.Type

# forward
carlog.addHandler(ForwardingHandler(cloudlog))


def obd_callback(params: Params) -> ObdCallback:
  def set_obd_multiplexing(obd_multiplexing: bool):
    if params.get_bool("ObdMultiplexingEnabled") != obd_multiplexing:
      cloudlog.warning(f"Setting OBD multiplexing to {obd_multiplexing}")
      params.remove("ObdMultiplexingChanged")
      params.put_bool("ObdMultiplexingEnabled", obd_multiplexing)
      params.get_bool("ObdMultiplexingChanged", block=True)
      cloudlog.warning("OBD multiplexing set successfully")
  return set_obd_multiplexing


def can_comm_callbacks(logcan: messaging.SubSocket, sendcan: messaging.PubSocket) -> tuple[CanRecvCallable, CanSendCallable]:
  def can_recv(wait_for_one: bool = False) -> list[list[CanData]]:
    """
    wait_for_one: wait the normal logcan socket timeout for a CAN packet, may return empty list if nothing comes

    Returns: CAN packets comprised of CanData objects for easy access
    """
    ret = []
    for can in messaging.drain_sock(logcan, wait_for_one=wait_for_one):
      ret.append([CanData(msg.address, msg.dat, msg.src) for msg in can.can])
    return ret

  def can_send(msgs: list[CanData]) -> None:
    sendcan.send(can_list_to_can_capnp(msgs, msgtype='sendcan'))

  return can_recv, can_send


class Car:
  CI: CarInterfaceBase
  CP: car.CarParams

  def __init__(self, CI=None) -> None:
    self.can_sock = messaging.sub_sock('can', timeout=20)
    self.sm = messaging.SubMaster(['pandaStates', 'carControl', 'onroadEvents', 'carrotMan', 'longitudinalPlan',
                                   'radarState', 'modelV2', 'drivingModelData', 'customReservedRawData0',
                                   'liveParameters', 'livePose', 'selfdriveState', 'lateralPlan',
                                   'navInstructionCarrot', 'navInstruction'])
    self.pm = messaging.PubMaster(['sendcan', 'carState', 'carParams', 'carOutput', 'customReservedRawData1',
                                   'customReservedRawData2'])

    self.can_rcv_cum_timeout_counter = 0

    self.CC_prev = car.CarControl.new_message()
    self.CS_prev = car.CarState.new_message()
    self.initialized_prev = False
    self.forced_offroad_observer = False
    self.lateral_startup = LateralStartupGate()
    self.cruise_main_toggle = CruiseMainOpenpilotToggle(ButtonType.mainCruise)

    self.last_actuators_output = structs.CarControl.Actuators()

    self.params = Params()

    self.can_callbacks = can_comm_callbacks(self.can_sock, self.pm.sock['sendcan'])

    is_release = True #self.params.get_bool("IsReleaseBranch")

    if CI is None:
      # wait for one pandaState and one CAN packet
      print("Waiting for CAN messages...")
      while True:
        can = messaging.recv_one_retry(self.can_sock)
        if len(can.can) > 0:
          break

      alpha_long_allowed = self.params.get_bool("AlphaLongitudinalEnabled")
      num_pandas = len(messaging.recv_one_retry(self.sm.sock['pandaStates']).pandaStates)

      cached_params = None
      cached_params_raw = self.params.get("CarParamsCache")
      if cached_params_raw is not None:
        with car.CarParams.from_bytes(cached_params_raw) as _cached_params:
          cached_params = _cached_params

      self.CI = get_car(*self.can_callbacks, obd_callback(self.params), alpha_long_allowed, is_release, num_pandas, cached_params,
                        auto_long=self.params.get_bool("SunnyAutoLongitudinal"))
      self.CP = self.CI.CP
      battery_level.read_at_start(self.CP, self.params, *self.can_callbacks)

      # continue onto next fingerprinting step in pandad
      self.params.put_bool("FirmwareQueryDone", True)
    else:
      self.CI, self.CP = CI, CI.CP

    self.CP.alternativeExperience = get_alternative_experience(self.params.get_bool("DisengageOnAccelerator"))
    openpilot_enabled_toggle = self.params.get_bool("OpenpilotEnabledToggle")
    controller_available = self.CI.CC is not None and openpilot_enabled_toggle and not self.CP.dashcamOnly
    self.CP.passive = not controller_available or self.CP.dashcamOnly
    try:
      cruise_planner = self.params.get_int("SunnyCruisePlanner")
    except UnknownKeyName:
      # A staged update can briefly run new Python with the previous native parameter registry.
      cruise_planner = 0
      cloudlog.warning("Cruise planner selection awaits the updated parameter registry")
    self.CP.drivingPlannerMode = selected_sunny_mode(self.CP, cruise_planner)
    self.cluster_corners = getattr(self.CI.CC, 'cluster_corners', None)
    self.cluster_corner_sock = None
    self.scene_sock = None
    self.scene_event = self.scene_tracks = self.scene_memory = None
    self.auto_corners = ()
    self.rear_zones = kia_cluster_scene.RearZones() if kia_cluster_scene.has_rear_zones(self.CP) else None
    if kia_cluster_scene.enabled(self.CP, self.params):
      self.scene_sock = messaging.sub_sock('drivingSceneObjects', conflate=True)
      self.scene_memory = kia_cluster_scene.SceneMemory()
      if self.params.get_int("EnableCornerRadar") == 0:
        try:
          self.auto_corners = tuple(kia_cluster_scene.auto_receivers(self.CP, self.CI.CC.CAN))
        except (OSError, KeyError) as exc:
          cloudlog.warning(f"Kia display corner radar DBC unavailable: {exc}")
    self.nav_lamp = NavLamp()
    # Lane change animation of the HDA2 clusters and the NAV lamp of every CAN-FD car whose speed we control
    self.cluster_lamps = (not self.CP.passive and self.CP.brand == 'hyundai' and self.CP.openpilotLongitudinalControl
                          and bool(self.CP.flags & HyundaiFlags.CANFD))
    self.sorento_nav = None
    if (not self.CP.passive and self.CP.carFingerprint == HYUNDAI.KIA_SORENTO_2024
        and self.CP.openpilotLongitudinalControl and self.CP.flags & HyundaiFlags.CAMERA_SCC):
      self.sorento_nav = messaging.SubMaster(['navInstructionCarrot', 'carrotNavi'])
    self.raw_display_corners = None
    self.cluster_radar_enabled = self.cluster_corners is not None and not self.CP.passive and self.params.get_int("EnableCornerRadar") > 0
    if self.scene_sock is not None or self.cluster_radar_enabled:
      self.cluster_corner_sock = messaging.sub_sock('liveTracks', conflate=True)
    if self.cluster_radar_enabled and self.CI.CC.ev6_mode0_display:
      can = self.CI.CC.CAN
      try:
        self.raw_display_corners = EV6DisplayCorner180((can.ACAN, can.ECAN, can.CAM), self.cluster_corners)
      except (OSError, KeyError) as exc:
        cloudlog.warning(f"EV6 cluster corner radar DBC unavailable: {exc}")
      else:
        self.CI.CC.raw_display_corners = self.raw_display_corners
    if self.CP.passive:
      if self.CP.visionPlannerSetup:
        self.CP.visionPlannerSetup = "passive"
      safety_config = structs.CarParams.SafetyConfig()
      safety_config.safetyModel = structs.CarParams.SafetyModel.noOutput
      self.CP.safetyConfigs = [safety_config]
    self.tesla_signals = TeslaTurnSignals.from_car_params(self.CP, enabled=self.params.get_bool("TeslaAutoTurnSignals"))
    if self.CP.brand == "tesla":
      self.tesla_signals.lane_assistance = TeslaLaneSignals(
        manual=self.params.get_bool("TeslaManualLaneSignals"),
        desire=self.params.get_bool("TeslaModelDesireSignals"), path=self.params.get_bool("TeslaModelPathSignals"))
    self.tesla_signal_status = None if self.CP.brand == "tesla" else self.tesla_signals.status
    self.tesla_signal_log_ns = 0
    stock_signal = native_indicator(self.CP)
    self.native_voice_indicator = NativeVoiceIndicator(stock_signal) if stock_signal else None
    self.spas_signals = SpasSignals(self.CP, self.params)
    self.park_steer, self.park_hold, self.park_move = ParkSteer(self.CP), ParkProbe(self.CP, self.params), ParkMove(self.CP, self.params)
    self.body_state = BodyState(self.CP)
    self.body_control = BodyControl(self.CP, self.body_state)
    self.icon_test, self.cluster_turn = ClusterIconTest(self.CP), ClusterTurn(self.CP)
    self.spas_signal_status = None
    self.spas_signal_log_at = 0.
    self.nav_showing_prev = ""
    self.nav_publish_frame = 0
    self.nav_status_failed = False

    if self.CP.secOcRequired:
      # Copy user key if available
      try:
        with open("/cache/params/SecOCKey") as f:
          user_key = f.readline().strip()
          if len(user_key) == 32:
            self.params.put("SecOCKey", user_key)
      except Exception:
        pass

      secoc_key = self.params.get("SecOCKey")
      if secoc_key is not None:
        saved_secoc_key = bytes.fromhex(secoc_key.strip())
        if len(saved_secoc_key) == 16:
          self.CP.secOcKeyAvailable = True
          self.CI.CS.secoc_key = saved_secoc_key
          if controller_available:
            self.CI.CC.secoc_key = saved_secoc_key
        else:
          cloudlog.warning("Saved SecOC key is invalid")

    # Write previous route's CarParams
    prev_cp = self.params.get("CarParamsPersistent")
    if prev_cp is not None:
      self.params.put("CarParamsPrevRoute", prev_cp)

    # Write CarParams for controls and radard
    cp_bytes = self.CP.to_bytes()
    self.params.put("CarParams", cp_bytes)
    self.params.put_nonblocking("CarParamsCache", cp_bytes)
    self.params.put_nonblocking("CarParamsPersistent", cp_bytes)

    self.mock_carstate = MockCarState()
    self.v_cruise_helper = VCruiseCarrot(self.CP, cached_settings=True)
    self.driver_set_speed = VCruiseHelper(self.CP)
    self.driver_set_speed.refresh_long_press_step(self.params)

    self.is_metric = self.params.get_bool("IsMetric")
    self.experimental_mode = self.params.get_bool("ExperimentalMode")

    #self.t1 = time.monotonic()
    #self.t2 = self.t1
    #self.t3 = self.t2
    # card is driven by can recv, expected at 100Hz
    self.rk = Ratekeeper(100, print_delay_threshold=None)
    self.card_diag_recv_ns = 0
    self.card_diag_prev_recv_ns = 0
    self.card_diag_frames = 0
    self.card_diag_loop_max_us = 0
    self.card_diag_process_max_us = 0
    self.card_diag_slow_loop = 0
    self.card_diag_slow_process = 0
    self.card_diag_can_timeouts = 0
    self.xiaoge_vision_result: XiaogeVisionResult | None = None
    self.xiaoge_blindspot_sources = (False, False, False, False)
    self.xiaoge_blindspot_sources_published = None
    self.xiaoge_blindspot_sources_published_ns = 0
    self.xiaoge_vision_error_log_at_ns = 0
    self.card_diag_stage_names = ('decode', 'ci_update', 'sm_update', 'vision', 'state_tail',
                                  'state_total', 'publish', 'apply', 'sendcan', 'total')
    self.card_diag_stage_current = dict.fromkeys(self.card_diag_stage_names, 0)
    self.card_diag_stage_sum_us = dict.fromkeys(self.card_diag_stage_names, 0)
    self.card_diag_stage_max_us = dict.fromkeys(self.card_diag_stage_names, 0)
    self.runtime_diagnostics = RuntimeDiagnostics('card', cloudlog.event, peak_metric='state_tail_ms')

  def _log_tesla_signals(self, CS, now: int) -> None:
    changed = self.tesla_signals.status != self.tesla_signal_status
    if not changed and (self.tesla_signals.session is None or now - self.tesla_signal_log_ns < 1_000_000_000):
      return
    cloudlog.event("tesla_auto_turn_signal", **self.tesla_signals.diagnostics(now),
                   driver_valid=CS.turnSignalDriverValid, driver_direction=CS.turnSignalDriverDirection,
                   stalk_counts=(CS.leftBlinkerStalkCount, CS.rightBlinkerStalkCount))
    self.tesla_signal_status = self.tesla_signals.status
    self.tesla_signal_log_ns = now

  def state_update(self) -> car.CarState:
    """carState update loop, driven by can"""

    can_strs = messaging.drain_sock_raw(self.can_sock, wait_for_one=True)
    recv_ns = time.monotonic_ns()
    if self.card_diag_prev_recv_ns != 0:
      loop_us = (recv_ns - self.card_diag_prev_recv_ns) // 1000
      self.card_diag_loop_max_us = max(self.card_diag_loop_max_us, loop_us)
      self.card_diag_slow_loop += loop_us > 12000
    self.card_diag_prev_recv_ns = recv_ns
    self.card_diag_recv_ns = recv_ns
    can_list = can_capnp_to_list(can_strs)
    decode_done_ns = time.monotonic_ns()

    # Update carState from CAN
    # joongyu01/speedcam: camera skips and section unlock (+ / gas tap) apply only while engaged,
    # and a section unlocks only when the set speed is above its cap.
    self.CI.CS.speedcam_engaged = self.sm['carControl'].enabled
    self.CI.CS.speedcam_v_cruise = self.driver_set_speed.v_cruise_kph
    CS = self.CI.update(can_list)
    self.spas_signals.observe(can_list, time.monotonic())
    self.body_state.observe(can_list, time.monotonic())
    self.body_control.observe(can_list, time.monotonic())
    self.park_steer.observe(can_list, time.monotonic())
    self.park_hold.observe(can_list, time.monotonic())
    self.park_move.observe(can_list, time.monotonic())
    # Our own nav/phone lamp must not reach carState consumers (no lane change/desire from it);
    # the driver stalk side and hazards pass. Raw phase stays in turnLampState for feedback.
    self.spas_signals.mask_car_state(CS, time.monotonic())
    if self.CP.brand == 'mock':
      CS = self.mock_carstate.update(CS)
    ci_done_ns = time.monotonic_ns()

    self.sm.update(0)
    sm_done_ns = time.monotonic_ns()
    if self.raw_display_corners is not None or self.auto_corners:
      model = self.sm['modelV2'] if self.sm.valid['modelV2'] and self.sm.alive['modelV2'] else None
      stamp = can_list[-1][0] if REPLAY and can_list else sm_done_ns
      if self.raw_display_corners is not None:
        self.raw_display_corners.update(can_list, model, CS, stamp)
      for receiver in self.auto_corners:
        receiver.update(can_list, model, CS, stamp)
    if self.CP.brand == "tesla":
      signal_now = can_list[-1][0] if REPLAY and can_list else time.clock_gettime_ns(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))
      self.tesla_signals.observe_driver(CS, signal_now)
      self.tesla_signals.observe(can_list, signal_now)
      urgent_sends = self.tesla_signals.take_sends(signal_now, cancel_only=True)
      if urgent_sends:
        self.can_callbacks[1](urgent_sends)
      CS.autoTurnSignalDirection = self.tesla_signals.owned_direction
      CS.autoTurnSignalReadyRequestId = self.tesla_signals.ready_request_id(signal_now)
      CS.autoTurnSignalStatus = self.tesla_signals.status if self.CP.brand == "tesla" else ""
      self._log_tesla_signals(CS, signal_now)
    if self.sm.updated['customReservedRawData0']:
      try:
        self.xiaoge_vision_result = parse_xiaoge_vision_payload(bytes(self.sm['customReservedRawData0']))
      except (UnicodeDecodeError, ValueError, TypeError) as error:
        self.xiaoge_vision_result = None
        if sm_done_ns - self.xiaoge_vision_error_log_at_ns >= XIAOGE_LANE_ERROR_LOG_INTERVAL_NS:
          cloudlog.warning(f"invalid Xiaoge vision payload: {error}")
          self.xiaoge_vision_error_log_at_ns = sm_done_ns
    left_oem, right_oem = bool(CS.leftBlindspot), bool(CS.rightBlindspot)
    left_vision, right_vision = xiaoge_blindspot_vision(self.xiaoge_vision_result, sm_done_ns)
    self.xiaoge_blindspot_sources = (left_oem, right_oem, left_vision, right_vision)
    CS.leftBlindspotOem = left_oem
    CS.rightBlindspotOem = right_oem
    CS.leftBlindspotOnnx = left_vision
    CS.rightBlindspotOnnx = right_vision
    CS.blindspotSplitSourcesValid = True
    apply_xiaoge_vision_result(CS, self.xiaoge_vision_result, sm_done_ns)
    #self.t1 = time.monotonic()

    can_rcv_valid = len(can_strs) > 0

    # Check for CAN timeout
    if not can_rcv_valid:
      self.can_rcv_cum_timeout_counter += 1
      self.card_diag_can_timeouts += 1

    if can_rcv_valid and REPLAY:
      self.can_log_mono_time = messaging.log_from_bytes(can_strs[0]).logMonoTime

    # radarcan consumes the CAN stream independently. These bounds preserve the
    # old update_carrot(CS.vEgo, CS.aEgo, ..., can_list) association exactly.
    CS.radarInput.firstCanMonoTime = can_list[0][0] if can_list else 0
    CS.radarInput.lastCanMonoTime = can_list[-1][0] if can_list else 0
    CS.radarInput.canPacketCount = len(can_list)
    CS.radarInput.receiveMonoTime = self.can_log_mono_time if REPLAY and can_rcv_valid else recv_ns
    vision_done_ns = time.monotonic_ns()
    #self.t2 = time.monotonic()

    enabled = self.sm['carControl'].enabled
    self.driver_set_speed.update_v_cruise(CS, enabled, self.is_metric)
    self.v_cruise_helper.speedcam_gas_tok_consumed = getattr(self.CI.CS, "speedcam_gas_tok_consumed", False)
    self.v_cruise_helper.update_v_cruise(CS, self.sm, self.is_metric)
    if enabled and not self.CC_prev.enabled:
      self.v_cruise_helper.initialize_v_cruise(self.CS_prev, self.experimental_mode)
      self.driver_set_speed.initialize_v_cruise(self.CS_prev, experimental_mode=False)

    CS.logCarrot = self.v_cruise_helper.log
    CS.vCruise = float(self.driver_set_speed.v_cruise_kph)
    CS.vCruiseCluster = float(self.driver_set_speed.v_cruise_cluster_kph)
    if self.v_cruise_helper._paddle_decel_active:
      CS.vCruise = CS.vCruiseCluster = 0.
    CS.softHoldActive = self.v_cruise_helper._soft_hold_active
    CS.cruiseCancelState = self.v_cruise_helper._cruise_cancel_state
    CS.activateCruise = self.v_cruise_helper._activate_cruise
    CS.latEnabled = self.v_cruise_helper._lat_enabled
    CS.useLaneLineSpeed = self.v_cruise_helper.useLaneLineSpeedApply
    CS.carrotCruise = 1 if self.v_cruise_helper.carrot_cruise_active else 0

    self.CI.CS.softHoldActive = CS.softHoldActive
    state_done_ns = time.monotonic_ns()
    self.card_diag_stage_current = {
      'decode': (decode_done_ns - recv_ns) // 1000,
      'ci_update': (ci_done_ns - decode_done_ns) // 1000,
      'sm_update': (sm_done_ns - ci_done_ns) // 1000,
      'vision': (vision_done_ns - sm_done_ns) // 1000,
      'state_tail': (state_done_ns - vision_done_ns) // 1000,
      'state_total': (state_done_ns - recv_ns) // 1000,
      'publish': 0,
      'apply': 0,
      'sendcan': 0,
      'total': 0,
    }
    return CS

  def state_publish(self, CS: car.CarState):
    """carState and carParams publish loop"""

    # carParams - logged every 50 seconds (> 1 per segment)
    if self.sm.frame % int(50. / DT_CTRL) == 0:
      cp_send = messaging.new_message('carParams')
      cp_send.valid = True
      cp_send.carParams = self.CP
      self.pm.send('carParams', cp_send)

    # publish new carOutput
    co_send = messaging.new_message('carOutput')
    co_send.valid = self.sm.all_checks(['carControl'])
    co_send.carOutput.actuatorsOutput = self.last_actuators_output
    self.pm.send('carOutput', co_send)

    now_ns = time.monotonic_ns()
    # Nav signal sharing of customReservedRawData1: while our nav lamp is actually lit it
    # carries b"left"/b"right" at 10 Hz (modeld go-ahead) and the xiaoge source JSON below
    # is held; b"" once when it goes out, then the JSON resumes. Consumers must ignore the
    # other payload shape. customReservedRawData2 carries who-signals status JSON at 10 Hz.
    nav_showing = ""
    if self.spas_signals.kick and not self.spas_signals.nav_failed:
      try:
        nav_showing = self.spas_signals.nav.showing()
        self.nav_publish_frame += 1
        if nav_showing and self.nav_publish_frame % 10 == 0 or nav_showing != self.nav_showing_prev:
          payload = nav_showing.encode()
          nav_msg = messaging.new_message("customReservedRawData1", size=len(payload), valid=True)
          nav_msg.customReservedRawData1 = payload
          self.pm.send("customReservedRawData1", nav_msg)
      except Exception:
        cloudlog.exception("nav turn signal")
        self.spas_signals.nav_failed = True
        nav_showing = ""
      if self.nav_publish_frame % 10 == 0 and not self.nav_status_failed:
        try:  # only what the web page shows, the lamps go on without it
          payload = json.dumps(self.spas_signals.nav.status_dict(), separators=(",", ":")).encode()
          status_msg = messaging.new_message("customReservedRawData2", size=len(payload), valid=True)
          status_msg.customReservedRawData2 = payload
          self.pm.send("customReservedRawData2", status_msg)
        except Exception:
          cloudlog.exception("nav turn signal status")
          self.nav_status_failed = True
    self.nav_showing_prev = nav_showing
    sources = self.xiaoge_blindspot_sources
    if not nav_showing and (sources != self.xiaoge_blindspot_sources_published or
       now_ns - self.xiaoge_blindspot_sources_published_ns >= XIAOGE_SOURCE_HEARTBEAT_NS):
      payload = json.dumps({
        "type": "xiaogeBlindspotSources",
        "version": 1,
        "receivedMonoTimeNanos": now_ns,
        "left": {"oem": sources[0], "vision": sources[2]},
        "right": {"oem": sources[1], "vision": sources[3]},
      }, separators=(",", ":")).encode()
      source_msg = messaging.new_message("customReservedRawData1", size=len(payload), valid=True)
      source_msg.customReservedRawData1 = payload
      self.pm.send("customReservedRawData1", source_msg)
      self.xiaoge_blindspot_sources_published = sources
      self.xiaoge_blindspot_sources_published_ns = now_ns

    # Publish source metadata before the merged carState so UI never sees a new warning with old source colors.
    cs_send = messaging.new_message('carState')
    cs_send.valid = CS.canValid
    cs_send.carState = CS
    cs_send.carState.canErrorCounter = self.can_rcv_cum_timeout_counter
    cs_send.carState.cumLagMs = -self.rk.remaining * 1000.
    self.pm.send('carState', cs_send)

  def controls_update(self, CS: car.CarState, CC: car.CarControl):
    """control update loop, driven by carControl"""

    if self.body_control.enabled and self.initialized_prev:
      body_sends = self.body_control.update(CS, self.sm, time.monotonic())
      if body_sends:
        self.pm.send('sendcan', can_list_to_can_capnp(body_sends, msgtype='sendcan', valid=CS.canValid))

    if self.spas_signals.enabled:
      spas_sends = self.spas_signals.update(CS, self.sm, time.monotonic(), self.initialized_prev, self.CI.CC.frame)
      lamp = bool(spas_sends) or self.spas_signals.session.state != 'idle' or CS.leftBlinker or CS.rightBlinker
      # One of them at a time, they use the same messages
      steering, holding, moving = (p.phase is not None for p in (self.park_steer, self.park_hold, self.park_move))
      spas_sends = [*spas_sends, *self.park_steer.update(CS, self.sm, lamp or holding or moving, time.monotonic()),
                    *self.park_hold.update(CS, self.sm, lamp or steering or moving, time.monotonic()),
                    *self.park_move.update(CS, self.sm, lamp or steering or holding, time.monotonic())]
      if spas_sends:
        self.pm.send('sendcan', can_list_to_can_capnp(spas_sends, msgtype='sendcan', valid=CS.canValid))
      CC = CC.as_builder()
      CC.hudControl.physicalBlinkerHold = self.spas_signals.hold_value
      CC = CC.as_reader()
      signal = self.spas_signals
      if signal.status != self.spas_signal_status or ((signal.session.state != 'idle' or signal.test_direct and signal.test_request is not None) and time.monotonic() >= self.spas_signal_log_at):
        cloudlog.event('hyundai_spas', state=signal.session.state, reason=signal.session.reason,
                       request=signal.session.request, direction=signal.session.direction,
                       left=CS.leftBlinker, right=CS.rightBlinker, hold=signal.hold_value,
                       trial=signal.test_setting, trial_status=signal.status,
                       nav_by=signal.nav.session_source, nav_showing=signal.nav.showing(),
                       nav_given_up=signal.nav.given_up, nav_failed=signal.nav_failed,
                       restored_ack=signal.session.restore_ack, stock_resumed=signal.session.stock_resumed)
        self.spas_signal_status = signal.status
        self.spas_signal_log_at = time.monotonic()+1.


    if not self.initialized_prev:
      # Initialize CarInterface, once controls are ready
      # TODO: this can make us miss at least a few cycles when doing an ECU knockout
      self.CI.init(self.CP, *self.can_callbacks)
      # signal pandad to switch to car safety mode
      self.params.put_bool_nonblocking("ControlsReady", True)

    if self.sm.all_alive(['carControl']):
      # A queued control may predate the first invalid vehicle sample.
      impact_reboot = self.params.get_bool("ImpactDashcamReboot")
      if impact_reboot or not CS.canValid or CS.canTimeout or not self.sm.valid['carControl']:
        CC = CC.as_builder()
        CC.enabled = CC.latActive = CC.longActive = False
        CC.actuators = car.CarControl.Actuators.new_message()
        CC.cruiseControl.resume = CC.cruiseControl.override = False
        CC.cruiseControl.cancel = CS.cruiseState.enabled
        CC = CC.as_reader()
      if self.spas_signals.enabled and self.park_move.phase is not None and CC.latActive:
        # The parking messages have the wheel, AlwaysLateral must not take it in D
        CC = CC.as_builder()
        CC.latActive = False
        CC = CC.as_reader()
      # Independently confirm startup once at the final application boundary.
      # Later input failures do not rearm this process-lifetime latch.
      lateral_ready = self.lateral_startup.update(self.sm, CS, 'carControl')
      if CC.latActive and not lateral_ready:
        CC = CC.as_builder()
        CC.latActive = False
        CC.actuators.torque = 0.0
        CC.actuators.steeringAngleDeg = CS.steeringAngleDeg
        CC.actuators.curvature = 0.0
        CC = CC.as_reader()
      # send car controls over can
      apply_start_ns = time.monotonic_ns()
      now_nanos = self.can_log_mono_time if REPLAY else int(time.monotonic() * 1e9)
      model_v2 = self.sm['modelV2'] if self.sm.valid['modelV2'] and self.sm.alive['modelV2'] else None
      radar_state = self.sm['radarState'] if self.sm.valid['radarState'] and self.sm.alive['radarState'] else None
      if self.cluster_corner_sock is not None:
        tracks = messaging.recv_one_or_none(self.cluster_corner_sock)
        if tracks is not None:
          if self.scene_sock is not None:
            self.scene_tracks = tracks
          if self.cluster_radar_enabled:
            self.cluster_corners.update(tracks, model_v2 if CS.canValid else None, now_nanos)
        if self.scene_sock is not None and self.CI.CC.frame % 5 == 0:
          scene = messaging.recv_one_or_none(self.scene_sock)
          if scene is not None:
            self.scene_event = scene
          boot_nanos = None if REPLAY else time.clock_gettime_ns(getattr(time, 'CLOCK_BOOTTIME', time.CLOCK_MONOTONIC))
          self.CI.CS.cluster_scene_slots = (self.scene_memory.steady.update(kia_cluster_scene.scene_slots(
            self.scene_event, self.scene_tracks, model_v2, radar_state, now_nanos, boot_nanos,
            remembered=self.scene_memory.update(self.scene_event, CS, now_nanos, boot_nanos),
            adrv_only=not (self.CP.flags & HyundaiFlags.CAMERA_SCC), receivers=self.auto_corners,
            side_icon_spacing=kia_hda2_rear_objects(self.CP),
            rear_zones=self.rear_zones.update(self.CI.CS.cp_bsm, now_nanos) if self.rear_zones is not None else (),
          ), now_nanos) if CS.canValid and not CS.canTimeout else {})
      self.icon_test.update(self.CI.CS, CS, CC.enabled or CC.latActive or CC.longActive, time.monotonic())
      native_cancelled = CS.cruiseCancelState and (CC.leftBlinker or CC.rightBlinker or CC.assistantLaneSignalId)
      if native_cancelled or (CC.assistantLaneSignalId and not (CC.latActive and model_v2 is not None and
          model_v2.meta.assistantLaneSignalRoute == 'native' and model_v2.meta.assistantLaneSignalId == CC.assistantLaneSignalId and
          all(self.sm.alive[k] and self.sm.valid[k] and 0 <= time.monotonic()-self.sm.recv_time[k] < .2 for k in ('carControl', 'modelV2')))):
        CC = CC.as_builder()
        CC.leftBlinker = CC.rightBlinker = False
        CC.assistantLaneSignalId = ''
        CC = CC.as_reader()
      if self.cluster_lamps:
        panda_index = self.CI.CC.CAN.offset // 4
        changing, nav_active = executing_indicators(self.sm, CS, CC, now_nanos, panda_index, pcm_cruise=self.CP.pcmCruise)
        self.CI.CC.ev6_indicator_tick = (now_nanos, changing, self.nav_lamp.update(self.sm, CC, now_nanos, nav_active))
      if self.sorento_nav is not None and self.CI.CC.frame % 5 == 0:
        self.sorento_nav.update(0)
        self.CI.CS.cluster_road_limit_kph = sorento_road_limit_kph(self.sorento_nav, now_nanos)
      self.last_actuators_output, can_sends = self.CI.apply(CC, now_nanos, model_v2, radar_state)
      can_sends.extend(self.cluster_turn.update(self.sm, CS.vEgo, time.monotonic()))
      if self.tesla_signals.configured:
        fresh = all(self.sm.seen[s] and self.sm.alive[s] and self.sm.valid[s] and
                    0 <= time.monotonic() - self.sm.recv_time[s] <= 0.2 for s in ('carControl', 'modelV2'))
        signal_now = now_nanos if REPLAY else time.clock_gettime_ns(getattr(time, "CLOCK_BOOTTIME", time.CLOCK_MONOTONIC))
        turn_hold_allowed = False
        if lateral_ready and not impact_reboot and not CC.latActive:
          turn_hold_allowed, _ = turn_signal_context(self.sm, CS, time.monotonic(), signal_now, self.params.get_bool("AlwaysLateral"))
        lamp_intent = self.tesla_signals.lane_assistance.update(
          CS, CC, self.sm['modelV2'], self.xiaoge_vision_result, time.monotonic_ns(),
          allowed=fresh and lateral_ready and not impact_reboot and not CS.cruiseCancelState,
          busy=bool(self.sm['modelV2'].meta.autoTurnSignalDirection.raw) or
               (self.tesla_signals.session is not None and not self.tesla_signals.session.lamp_only))
        can_sends.extend(self.tesla_signals.update(CS, CC, self.sm['modelV2'].meta, fresh, signal_now,
                                                 turn_hold_allowed=turn_hold_allowed, lamp_intent=lamp_intent))
      apply_done_ns = time.monotonic_ns()
      self.pm.send('sendcan', can_list_to_can_capnp(can_sends, msgtype='sendcan', valid=CS.canValid))
      sendcan_done_ns = time.monotonic_ns()
      if self.native_voice_indicator is not None:
        self.native_voice_indicator.update(sendcan_done_ns * 1e-9, CC, CS, self.CI.CS, can_sends)

      process_us = (sendcan_done_ns - self.card_diag_recv_ns) // 1000
      self.card_diag_stage_current['apply'] = (apply_done_ns - apply_start_ns) // 1000
      self.card_diag_stage_current['sendcan'] = (sendcan_done_ns - apply_done_ns) // 1000
      self.card_diag_stage_current['total'] = process_us
      for name in self.card_diag_stage_names:
        stage_us = self.card_diag_stage_current[name]
        self.card_diag_stage_sum_us[name] += stage_us
        self.card_diag_stage_max_us[name] = max(self.card_diag_stage_max_us[name], stage_us)
      self.card_diag_process_max_us = max(self.card_diag_process_max_us, process_us)
      self.card_diag_slow_process += process_us > 5000
      self.card_diag_frames += 1
      if self.card_diag_frames >= 100:
        if should_log_card_diagnostics(self.card_diag_loop_max_us, self.card_diag_process_max_us, self.card_diag_can_timeouts):
          print(f"card_sendcan_diag: can_timeouts={self.card_diag_can_timeouts}, "
                f"loop_max_us={self.card_diag_loop_max_us}, process_max_us={self.card_diag_process_max_us}, "
                f"loop_over_12ms={self.card_diag_slow_loop}, process_over_5ms={self.card_diag_slow_process}")
          print(f"card_stage_state_diag: decode_avg_us={self.card_diag_stage_sum_us['decode'] // self.card_diag_frames}, "
                f"decode_max_us={self.card_diag_stage_max_us['decode']}, "
                f"ci_avg_us={self.card_diag_stage_sum_us['ci_update'] // self.card_diag_frames}, "
                f"ci_max_us={self.card_diag_stage_max_us['ci_update']}, "
                f"sm_avg_us={self.card_diag_stage_sum_us['sm_update'] // self.card_diag_frames}, "
                f"sm_max_us={self.card_diag_stage_max_us['sm_update']}, "
                f"vision_avg_us={self.card_diag_stage_sum_us['vision'] // self.card_diag_frames}, "
                f"vision_max_us={self.card_diag_stage_max_us['vision']}, "
                f"tail_avg_us={self.card_diag_stage_sum_us['state_tail'] // self.card_diag_frames}, "
                f"tail_max_us={self.card_diag_stage_max_us['state_tail']}, "
                f"state_avg_us={self.card_diag_stage_sum_us['state_total'] // self.card_diag_frames}, "
                f"state_max_us={self.card_diag_stage_max_us['state_total']}")
          print(f"card_stage_send_diag: publish_avg_us={self.card_diag_stage_sum_us['publish'] // self.card_diag_frames}, "
                f"publish_max_us={self.card_diag_stage_max_us['publish']}, "
                f"apply_avg_us={self.card_diag_stage_sum_us['apply'] // self.card_diag_frames}, "
                f"apply_max_us={self.card_diag_stage_max_us['apply']}, "
                f"sendcan_avg_us={self.card_diag_stage_sum_us['sendcan'] // self.card_diag_frames}, "
                f"sendcan_max_us={self.card_diag_stage_max_us['sendcan']}, "
                f"total_avg_us={self.card_diag_stage_sum_us['total'] // self.card_diag_frames}, "
                f"total_max_us={self.card_diag_stage_max_us['total']}")
        self.card_diag_frames = 0
        self.card_diag_loop_max_us = 0
        self.card_diag_process_max_us = 0
        self.card_diag_slow_loop = 0
        self.card_diag_slow_process = 0
        self.card_diag_can_timeouts = 0
        self.card_diag_stage_sum_us = dict.fromkeys(self.card_diag_stage_names, 0)
        self.card_diag_stage_max_us = dict.fromkeys(self.card_diag_stage_names, 0)

      self.CC_prev = CC

  def step(self):
    cpu_start = time.thread_time()
    CS = self.state_update()

    forced_offroad = (self.params.get_bool("ForceOffroad") or self.params.get_bool("ForceOffroadActive")
                      or self.params.get_bool("ForceOffroadObserver"))
    if forced_offroad and not self.forced_offroad_observer:
      self.forced_offroad_observer = True
      self.params.put_bool("ForceOffroadObserver", True)
    # Latch read-only until manager replaces this process. This also prevents
    # a queued old control from running during the offroad -> onroad handover.
    observe_only = self.forced_offroad_observer
    if observe_only:
      # Do not call CI.init/apply or the SPAS signal sender. Panda also enters
      # its normal offroad NO_OUTPUT mode through IsOnroad. Keep decoding CAN.
      self.initialized_prev = False
      self.last_actuators_output = car.CarControl.Actuators.new_message()

    if not observe_only and self.cruise_main_toggle.update(CS.buttonEvents, self.sm['carControl'].enabled):
      if self.CI.CC is not None and not self.CP.dashcamOnly:
        openpilot_enabled = not self.params.get_bool("OpenpilotEnabledToggle")
        cloudlog.warning(f"Cruise MAIN long press: setting OpenpilotEnabledToggle to {openpilot_enabled}")
        self.params.put_bool("OpenpilotEnabledToggle", openpilot_enabled)
        self.params.put_bool("OnroadCycleRequested", True)
      else:
        cloudlog.warning("Cruise MAIN long press ignored: vehicle has no openpilot controller")

    publish_start_ns = time.monotonic_ns()
    self.state_publish(CS)
    self.card_diag_stage_current['publish'] = (time.monotonic_ns() - publish_start_ns) // 1000

    initialized = (not any(e.name == EventName.selfdriveInitializing for e in self.sm['onroadEvents']) and
                   self.sm.seen['onroadEvents'])
    if not observe_only and not self.CP.passive and initialized:
      self.controls_update(CS, self.sm['carControl'])

    self.initialized_prev = initialized and not observe_only
    self.CS_prev = CS
    self.runtime_diagnostics.record(
      context={'can_backend': CAN_BACKEND},
      work_ms=(time.monotonic_ns() - self.card_diag_recv_ns) / 1e6,
      thread_cpu_ms=(time.thread_time() - cpu_start) * 1000,
      **{f'{name}_ms': value / 1000 for name, value in self.card_diag_stage_current.items()},
      **self.v_cruise_helper.cruise_stage_ms,
    )

  def params_thread(self, evt):
    while not evt.is_set():
      self.is_metric = self.params.get_bool("IsMetric")
      self.experimental_mode = self.params.get_bool("ExperimentalMode") and self.CP.openpilotLongitudinalControl
      try:
        self.driver_set_speed.refresh_long_press_step(self.params)
        self.v_cruise_helper.refresh_params()
      except (OSError, ValueError):
        pass  # Keep the last complete preferences; age telemetry records a stalled refresh.
      evt.wait(0.1)

  def card_thread(self):
    e = threading.Event()
    t = threading.Thread(target=self.params_thread, args=(e, ))
    try:
      t.start()
      while True:
        #start = time.monotonic()
        self.step()
        #if self.sm.frame % 100 == 0:
        #  print(f"elapsed time = {(self.t1 - start)*1000.:.2f}, {(self.t2 - self.t1)*1000.:.2f}, {(self.t3 - self.t1)*1000.:.2f}, {(time.monotonic() - self.t1)*1000.:.2f}")
        self.rk.monitor_time()
    finally:
      e.set()
      t.join()
    
def main():
  # Share core5 with lower-priority radard, leaving isolated core6 for camera work.
  config_realtime_process(5, Priority.CTRL_HIGH)
  car = Car()
  car.card_thread()


if __name__ == "__main__":
  main()
