import ast
import math
import time
from functools import partial
from numbers import Number
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.cereal import car, log
from openpilot.common.realtime import DT_CTRL
from openpilot.common.constants import CV
from openpilot.selfdrive.car.voice_indicator import set_lane_change_blinkers
from openpilot.selfdrive.selfdrived.vehicle_faults import CanControlInterlock, inhibit_faulted_controls
from opendbc.car.vehicle_model import VehicleModel
from opendbc.car.interfaces import CarInterfaceBase
from openpilot.selfdrive.controls.lib.drive_helpers import clip_curvature, get_lag_adjusted_curvature
from openpilot.selfdrive.controls.lib.latcontrol import MIN_LATERAL_CONTROL_SPEED
from openpilot.selfdrive.controls.lib.latcontrol_torque import LatControlTorque
from openpilot.selfdrive.controls.lib.hkg_phase1 import TurnInResponse, TurnPlan, low_speed_response_tau, smooth_curvature
from openpilot.selfdrive.controls.lib.lateral_readiness import LateralStartupGate, lateral_vehicle_parameters
from openpilot.selfdrive.controls.lib.steer_ratio import resolve_vehicle_model_steer_ratio
from openpilot.selfdrive.controls.tests.test_lateral_readiness import Messages


def control_fixture(phase1=False, cp_override=None, clock=time):
  # Execute the complete production state_control and actual torque controller,
  # replacing only IPC/settings, the longitudinal loop and hardware construction.
  path = Path(__file__).parents[1] / 'controlsd.py'
  tree = ast.parse(path.read_text(encoding='utf8'))
  cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Controls')
  names = {'lateral_control_allowed', 'state_control'}
  nodes = [n for n in tree.body + cls.body if isinstance(n, ast.FunctionDef) and n.name in names]
  ns = {'math': math, 'time': clock, 'np': np, 'Number': Number, 'car': car, 'DT_CTRL': DT_CTRL, 'CV': CV,
        'smooth_curvature': smooth_curvature, 'low_speed_response_tau': low_speed_response_tau,
        'MIN_LATERAL_CONTROL_SPEED': MIN_LATERAL_CONTROL_SPEED, 'LaneChangeState': log.LaneChangeState,
        'LaneChangeDirection': log.LaneChangeDirection, 'ACTUATOR_FIELDS': tuple(car.CarControl.Actuators.schema.fields),
        'clip_curvature': clip_curvature, 'get_lag_adjusted_curvature': get_lag_adjusted_curvature,
        'resolve_vehicle_model_steer_ratio': resolve_vehicle_model_steer_ratio,
        'lateral_vehicle_parameters': lateral_vehicle_parameters,
        'set_lane_change_blinkers': set_lane_change_blinkers,
        'inhibit_faulted_controls': inhibit_faulted_controls, 'LongCtrlState': car.CarControl.Actuators.LongControlState,
        'cloudlog': NS(error=lambda msg: pytest.fail(msg))}
  exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), ns)
  cp = car.CarParams.new_message(brand='hyundai', steerRatio=12.81, wheelbase=2.84, mass=1600,
                                 rotationalInertia=2700, centerToFront=1.136,
                                 tireStiffnessFront=100000, tireStiffnessRear=100000)
  torque = cp.lateralTuning.init('torque')
  torque.kp = 1.0
  torque.ki = 0.1
  torque.kf = 1.0
  torque.latAccelFactor = 2.963873863
  torque.friction = 0.07813665
  torque.useSteeringAngle = True
  cp = cp.as_reader() if cp_override is None else cp_override
  ci = NS(use_nnff=False, use_nnff_lite=False,
          torque_from_lateral_accel=lambda: partial(CarInterfaceBase.torque_from_lateral_accel_linear, None),
          get_pid_accel_limits=lambda *args: (-3.0, 2.0))
  sm = Messages()
  sm.update(longitudinalPlan=log.LongitudinalPlan.new_message(), radarState=NS(leadOne=NS(status=False)), carrotMan=NS(vTurnSpeed=100), liveDelay=NS(lateralDelay=0.1))
  sm.frame = 1
  sm.recv_time = {'modelV2': time.monotonic()}
  sm.recv_frame = {'longitudinalPlan': 1}
  sm['carState'].gearShifter = 'drive'
  sm['carState'].latEnabled = True
  settings = {'AlwaysLateral': True, 'SteerRatioRate': 88, 'CustomSR': 0, 'LatSmoothSec': 13}
  params = NS(get_float=lambda k: float(settings.get(k, 0)), get_int=lambda k: int(settings.get(k, 0)),
              get_bool=lambda k: bool(settings.get(k, False)))
  if cp.steerControlType == 'angle':
    from openpilot.selfdrive.controls.lib.latcontrol_angle import LatControlAngle
    lateral = LatControlAngle(cp, ci)
  else:
    lateral = LatControlTorque(cp, ci)
  control = NS(vision_profile_requested=False, sunny_profile=False, lat2v2_selected=False, lane_center=False, steering_selected=True, blinker_pause_speed=0.,
               hkg_phase1_enabled=phase1, kia_turn_enabled=False, turn_in=TurnInResponse(), turn_plan=TurnPlan(), CP=cp, CI=ci, sm=sm, params=params, VM=VehicleModel(cp), LaC=lateral,
               LoC=NS(reset=lambda: None, update=lambda *args, model_stop: (0.0, 0.0, 0.0), long_control_state='off'),
               carrot_controls=NS(lat_suspend_control=lambda cs, active: active), is_vw_meb=False,
               desired_curvature=0.0, lateral_startup=LateralStartupGate(), lateral_started=False, can_interlock=CanControlInterlock(),
               steer_limited_by_safety=False, give_way=None, phone_creep=NS(update=lambda *args: None), creeping=None)
  return control, lambda: ns['state_control'](control)


@pytest.mark.parametrize('fault', ['pandaCanFault', 'stockSccFault'])
def test_confirmed_vehicle_fault_blocks_always_lateral_in_full_control_loop(fault):
  control, step = control_fixture()
  control.sm['selfdriveState'].enabled = control.sm['selfdriveState'].active = True
  step()
  control.sm['onroadEvents'] = [log.OnroadEvent.new_message(name=fault)]
  cc, _ = step()
  assert not cc.enabled and not cc.latActive and not cc.longActive
  assert cc.actuators.torque == 0


def test_vehicle_data_loss_withdraws_both_axes_before_can_alert_is_published():
  control, step = control_fixture()
  control.CP = control.CP.as_builder()
  control.CP.openpilotLongitudinalControl = True
  state = control.sm['selfdriveState']
  state.enabled = state.active = True
  cc, _ = step()
  assert cc.latActive and cc.longActive
  control.sm['carState'].canValid = False
  cc, _ = step()
  assert not (cc.enabled or cc.latActive or cc.longActive)
  assert cc.actuators.torque == 0
  control.sm['carState'].canValid = True
  state.enabled = state.active = False
  cc, _ = step()
  assert not (cc.latActive or cc.longActive)
  state.enabled = state.active = True
  cc, _ = step()
  assert cc.latActive and cc.longActive


@pytest.mark.parametrize('enabled', [False, True])
def test_full_control_loop_waits_only_for_first_readiness(enabled):
  control, step = control_fixture()
  sm = control.sm
  sm['selfdriveState'].enabled = sm['selfdriveState'].active = enabled
  live = sm['liveParameters']
  sm['liveParameters'] = log.LiveParametersData.new_message()
  sm.seen['liveParameters'] = sm.seen['modelV2'] = False
  for _ in range(1500):  # longer than either initialization timeout
    cc, state = step()
    assert not cc.latActive and cc.actuators.torque == 0
    assert control.VM.sR == pytest.approx(12.81 * 0.88, rel=1e-6)
    assert abs(control.curvature) < 0.01
  sm['liveParameters'] = live
  sm.seen['liveParameters'] = sm.seen['modelV2'] = True
  control.desired_curvature = -0.15  # previous geometry/activation must not leak through
  cc, state = step()
  assert cc.latActive
  assert math.isfinite(cc.actuators.torque)
  assert abs(cc.actuators.curvature - control.curvature) < 0.001
  control.LaC.pid.i = 0.8
  sm.alive['modelV2'] = False
  cc, state = step()
  assert cc.latActive and control.LaC.pid.i > 0.7
  # Neither disengagement nor later invalidity rearms startup or nominal fallback.
  sm['carState'].latEnabled = False
  sm.valid['liveParameters'] = False
  live.steerRatio = 15.5
  cc, _ = step()
  assert not cc.latActive
  assert control.VM.sR == pytest.approx(15.5 * 0.88, rel=1e-6)
  assert control.LaC.pid.i > 0.7
  sm['carState'].latEnabled = True
  control.desired_curvature = 0.01
  cc, _ = step()
  assert cc.latActive and control.lateral_startup.ready
  assert cc.actuators.curvature > 0.005  # no new measured-curvature reset on reengagement


def test_normal_torque_reset_preserves_existing_integral_and_nn_history():
  control, _ = control_fixture()
  from collections import deque
  lac = control.LaC
  lac.use_nnff = True
  for name in ('lateral_accel_desired_deque', 'roll_deque', 'error_deque'):
    setattr(lac, name, deque([100.0] * 30, maxlen=30))
  lac.pid.i = 0.8
  lac.reset()
  assert lac.pid.i == 0.8
  assert len(lac.roll_deque) == len(lac.error_deque) == len(lac.lateral_accel_desired_deque) == 30


@pytest.mark.parametrize('meb', [False, True])
@pytest.mark.parametrize('active,lane,points', [(False, True, True), (True, False, True), (True, True, False), (True, True, True)])
def test_lane_tuning_reads_only_when_used_and_remains_live(active, lane, points, meb):
  control, step = control_fixture()
  control.lateral_startup.ready = True
  control.is_vw_meb = meb
  control.calibrated_pose = None
  control.meb_curvature_pid = NS(reset=lambda: None, update=lambda *a, **kw: 0.)
  reads = []
  original = control.params.get_float
  control.params.get_float = lambda key: (reads.append(key), original(key))[1]
  control.sm['carState'].latEnabled = active
  plan = control.sm['lateralPlan']
  plan.useLaneLines = lane
  if points:
    plan.psis = [0.] * 17
    plan.curvatures = [0.001] * 17
    plan.distances = list(range(17))
  for _ in range(2):
    reads.clear()
    step()
    for key in ('LatSmoothSec', 'SteerActuatorDelay'):
      assert reads.count(key) == int(active and lane and points)
    assert 'SteerRatioRate' in reads and 'CustomSR' in reads


@pytest.mark.parametrize('speed,target,faster', [(5., .01, True), (30., .0001, False)])
def test_phase1_runs_in_complete_control_loop_before_original_limits(speed, target, faster):
  outputs = []
  for enabled in (False, True):
    control, step = control_fixture(phase1=enabled)
    control.lateral_startup.ready = control.lateral_started = True
    control.desired_curvature = 0.
    control.sm['carState'].steeringAngleDeg = 0.
    control.sm['carState'].vEgo = control.sm['carState'].vEgoRaw = speed
    control.sm['modelV2'].action.desiredCurvature = target
    cc, _ = step()
    assert cc.latActive
    outputs.append(cc.actuators.curvature)
  assert (outputs[1] > outputs[0]) == faster
  assert all(0 < value < target for value in outputs)


@pytest.mark.parametrize('veto', ['driver', 'stale'])
def test_phase1_complete_loop_driver_and_stale_model_use_original_response(veto):
  outputs = []
  for enabled in (False, True):
    control, step = control_fixture(phase1=enabled)
    control.lateral_startup.ready = control.lateral_started = True
    control.desired_curvature = 0.
    control.sm['carState'].steeringAngleDeg = 0.
    control.sm['carState'].vEgo = control.sm['carState'].vEgoRaw = 30.
    control.sm['modelV2'].action.desiredCurvature = .0001
    if veto == 'driver':
      control.sm['carState'].steeringPressed = True
    else:
      control.sm.recv_time['modelV2'] = time.monotonic() - 1.
    outputs.append(step()[0].actuators.curvature)
  assert outputs[0] == outputs[1]

@pytest.mark.parametrize("selected,speed,left,right,expected", [
  (True, 4., True, False, False), (True, 4., False, True, False),
  (True, 4., True, True, True), (True, 4., False, False, True),
  (True, 12., True, False, True), (False, 12., False, False, False),
])
def test_sunny_lateral_selection_does_not_toggle_longitudinal(selected, speed, left, right, expected):
  control, step = control_fixture()
  cp = control.CP.as_builder()
  cp.openpilotLongitudinalControl = True
  control.CP = cp
  control.sunny_profile = 'sunny'
  control.steering_selected = selected
  control.blinker_pause_speed = 20 * CV.KPH_TO_MS
  sm = control.sm
  sm.valid["longitudinalPlan"] = sm.alive["longitudinalPlan"] = sm.freq_ok["longitudinalPlan"] = True
  sm["longitudinalPlan"].plannerProfile = "sunny"
  sm.recv_time["longitudinalPlan"] = time.monotonic()
  sm["carState"].vEgo, sm["carState"].leftBlinker, sm["carState"].rightBlinker = speed, left, right
  sm["selfdriveState"].enabled = sm["selfdriveState"].active = True
  cc, _ = step()
  assert cc.latActive == expected
  assert cc.longActive


@pytest.mark.parametrize('expected,received,stale,allowed', [
  ('sunnyRelease', 'sunnyRelease', False, True), ('sunnyVision', 'sunnyVision', False, True),
  ('sunnyVision', 'sunnyRelease', False, False), ('sunnyRelease', 'sunny', False, False),
  ('sunnyVision', 'sunnyVision', True, False),
])
def test_reference_longitudinal_requires_current_selected_profile(expected, received, stale, allowed):
  control, step = control_fixture()
  cp = control.CP.as_builder()
  cp.openpilotLongitudinalControl = True
  control.CP, control.sunny_profile = cp, expected
  sm = control.sm
  sm.valid['longitudinalPlan'] = sm.alive['longitudinalPlan'] = sm.freq_ok['longitudinalPlan'] = True
  sm.recv_time['longitudinalPlan'] = time.monotonic() - float(stale)
  sm['longitudinalPlan'].plannerProfile = received
  sm['selfdriveState'].enabled = sm['selfdriveState'].active = True
  cc, _ = step()
  assert cc.longActive == allowed


@pytest.mark.parametrize('phase1', [False, True])
def test_room_to_a_close_vehicle_is_added_once_and_not_filtered_up(phase1):
  control, step = control_fixture(phase1)
  control.sm['selfdriveState'].enabled = control.sm['selfdriveState'].active = True
  plain, plain_step = control_fixture(phase1)
  plain.sm['selfdriveState'].enabled = plain.sm['selfdriveState'].active = True
  way = control.give_way = NS(curvature=0.)
  control.beside = lambda *_: setattr(way, 'curvature', min(2e-4, way.curvature + 1e-6)) or way.curvature
  for _ in range(600):
    cc, usual = step()[0], plain_step()[0]
    assert abs(cc.actuators.curvature - usual.actuators.curvature) < 2e-4 + 1e-6
  assert cc.actuators.curvature - usual.actuators.curvature == pytest.approx(2e-4, rel=.02)
  assert control.steering_influence.endswith('+giveWay') or '+giveWay' in control.steering_influence
  control.beside = lambda *_: setattr(way, 'curvature', 0.) or 0.
  for _ in range(100):
    cc, usual = step()[0], plain_step()[0]
  assert cc.actuators.curvature == pytest.approx(usual.actuators.curvature, abs=1e-7)
