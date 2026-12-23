"""Run the unmodified controller methods and Flux implementation without AGNOS/Params or CAN."""
from abc import ABC, abstractmethod
import ast
from collections import deque
import json
import math
from pathlib import Path
from time import perf_counter_ns
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.cereal import log
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.pid import PIDController
from openpilot.selfdrive.modeld.constants import ModelConstants
from .network import WEIGHTS, forward
from .recording import diagnostic

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / 'openpilot/selfdrive/controls/lib'
SOURCE = LIB/'latcontrol_torque.py'


def definitions(path, namespace, only=None):
  tree = ast.parse(path.read_text(encoding='utf-8'))
  tree.body = [n for n in tree.body if not isinstance(n, (ast.Import, ast.ImportFrom)) and (only is None or getattr(n, 'name', None) == only)]
  exec(compile(tree, str(path), 'exec'), namespace)


def flux():
  env = {'np': np, 'json': json}
  definitions(ROOT/'opendbc_repo/opendbc/car/interfaces.py', env, 'FluxModel')
  return env['FluxModel'](WEIGHTS)


def controller(full=True, lite=False, source=SOURCE):
  ns = {'np': np, 'math': math, 'log': log, 'deque': deque, 'perf_counter_ns': perf_counter_ns, 'ModelConstants': ModelConstants,
        'FirstOrderFilter': FirstOrderFilter, 'PIDController': PIDController, 'ABC': ABC, 'abstractmethod': abstractmethod,
        'DT_CTRL': .01, 'CONTROL_N': 17, 'ACCELERATION_DUE_TO_GRAVITY': 9.81,
        'Params': lambda: NS(get_int=lambda key: 0, get_float=lambda key: 0.),
        'LatControlInputs': lambda *args: args, 'supports_phase1': lambda cp: False, 'supports_reserve': lambda cp: False,
        'uses_ev6_adas_torque': lambda cp: False, 'hkg_servo': NS(mode=lambda cp, params: 0),
        'ev6_angle_servo': NS(OFF=0),
        'LowSpeedSteerReserve': NS}
  definitions(LIB/'latcontrol.py', ns)
  definitions(source, ns)
  net = flux()
  calls = []

  def evaluate(x):
    calls.append(list(x))
    return net.evaluate(x)

  tune = NS(kp=.1, ki=.1, kf=.8, useSteeringAngle=True, steeringAngleDeadzoneDeg=0., latAccelFactor=3.2, latAccelOffset=0., friction=.1)
  cp = NS(steerLimitTimer=.4, lateralTuning=NS(torque=NS(as_builder=lambda: tune)), steerActuatorDelay=.1)
  ci = NS(use_nnff=full, use_nnff_lite=lite, lat_torque_nn_model=net, get_ff_nn=evaluate,
          torque_from_lateral_accel=lambda: lambda data, *args, **kwargs: data[0]/3.2)
  return ns['LatControlTorque'](cp, ci), ns, calls


def cycle(ctrl, accel=.5, active=True, model=True, override=False, speed=20., limited=False):
  cs = NS(vEgo=speed, aEgo=-.2, steeringRateDeg=.25, steeringAngleDeg=2., steeringPressed=override)
  vm = NS(get_steer_from_curvature=lambda *a: 0., calc_curvature=lambda angle, v, roll: angle/55)
  plan = NS(orientation=NS(x=[.001]*33, y=[.01]*33), acceleration=NS(y=[accel]*33), frameId=98)
  return ctrl.update(active, cs, vm, NS(roll=.01, angleOffsetDeg=.1), limited, accel/speed**2,
                     NS(orientationNED=[0., .01, 0.]), False, plan if model else None)


def test_frozen_batch_matches_actual_network():
  nn = flux()
  data = np.random.default_rng(461).normal(0, .25, (512, 18))
  data[:, 0] = np.linspace(1., 39., 512)
  np.testing.assert_allclose(forward(data), [nn.evaluate(list(x)) for x in data], rtol=0, atol=1e-6)


@pytest.mark.parametrize('full,lite,active,model,accel,mode,count', [
  (True, False, True, True, .5, 'full', 3), (True, False, True, True, -1.8, 'full', 4),
  (True, False, False, True, .5, 'inactive', 0), (True, False, True, False, .5, 'missingModel', 0),
  (False, True, True, True, .5, 'lite', 0), (False, False, True, True, .5, 'conventional', 0),
])
def test_wire_truth(full, lite, active, model, accel, mode, count):
  ctrl, _, calls = controller(full, lite)
  for i in range(1, 22):
    calls.clear()
    _, _, s = cycle(ctrl, accel, active, model)
    wrapper = log.Event.new_message()
    wrapper.init('controlsState').lateralControlState.torqueState = s
    with log.Event.from_bytes(wrapper.to_bytes()) as wire:
      state = wire.controlsState.lateralControlState.torqueState
      assert diagnostic(state) == mode and state.nnffCalls == len(calls) == count
      assert bool(state.nnffStageNs) == bool(count)
      assert state.nnffFrameId == (98 if count else 0)
      if count:
        assert state.f == pytest.approx(.8*state.nnffFeedforward)
      if count and i % 10 == 0 and state.nnffStageNs < 10_000_000:
        np.testing.assert_array_equal(list(state.nnLog), np.array(calls[-1], np.float32))
        assert forward([list(state.nnLog)])[0] == pytest.approx(state.nnffFeedforward, abs=1e-6)
      else:
        assert len(state.nnLog) == 0


def test_budget_and_invalid_or_old_schema():
  ctrl, env, _ = controller()
  ctrl.frame = 9
  env['perf_counter_ns'] = iter([1, 10_000_001]).__next__
  _, _, s = cycle(ctrl)
  assert diagnostic(s) == 'full' and s.nnffStageNs == 10_000_000 and not len(s.nnLog)
  s.nnffCalls = 2
  assert diagnostic(s) == 'invalid'
  s = log.ControlsState.LateralTorqueState.new_message()
  s.nnLog = [1.]*54
  assert diagnostic(s) == 'unknown'
  env['_record_nnff'](object(), 'full', NS(frameId=1), 3, 4, .1, [0.]*18)
  for elapsed in (0, -1, 2**32):
    env['_record_nnff'](s, 'full', NS(frameId=1), 3, elapsed, .1, None)
    assert diagnostic(s) == 'unknown'


def signature(result):
  torque, angle, state = result
  return torque, angle, tuple(getattr(state, k) for k in ('active', 'error', 'p', 'i', 'd', 'f', 'output', 'saturated',
                                                          'desiredLateralAccel', 'actualLateralAccel'))


def trajectory(ctrl, n=300):
  for i in range(n):
    speed = 3.+i % 32
    accel = min(2.5, .007*speed**2)*math.sin(i*.13)
    yield signature(cycle(ctrl, accel, i % 31 != 0, i % 27 != 0, i % 9 == 0, speed, i % 21 == 0))


@pytest.mark.parametrize('fault', ['clock_exception', 'clock_regression', 'observer_off'])
def test_observation_does_not_affect_outputs_or_history(fault):
  ctrl, env, _ = controller()
  baseline, _, _ = controller()
  if fault == 'observer_off':
    env['_record_nnff'] = lambda *args: None
  elif fault == 'clock_exception':
    env['perf_counter_ns'] = iter([]).__next__
  else:
    env['perf_counter_ns'] = iter(range(1000, 0, -1)).__next__
  assert list(trajectory(ctrl)) == list(trajectory(baseline))
  assert list(ctrl.roll_deque) == list(baseline.roll_deque)
  assert list(ctrl.lateral_accel_desired_deque) == list(baseline.lateral_accel_desired_deque)
