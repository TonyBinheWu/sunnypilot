"""Baseline stop-intent timing and same-cycle publication."""
import ast
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.controls.lib.drive_helpers import get_accel_from_plan


@pytest.mark.parametrize('threshold', [.07, .5])
def test_stop_waits_for_normal_action_horizon(threshold):
  # The removed preview used to request a stop on this approaching trajectory.
  times = np.array([0., .25, .5, 1., 1.25, 1.5, 2.25, 2.5])
  speeds = np.array([.6, .55, .34, .08, 0., 0., 0., 0.])
  accels = np.array([-.5, -.5, -.5, -.2, 0., 0., 0., 0.])
  _, should_stop, _, _ = get_accel_from_plan(speeds, accels, times, action_t=.25, vEgoStopping=threshold)
  assert not should_stop
  _, should_stop, _, _ = get_accel_from_plan(speeds, accels, times, action_t=1.25, vEgoStopping=threshold)
  assert should_stop


@pytest.mark.parametrize('mode', ['acc', 'blended'])
@pytest.mark.parametrize('mpc_stop', [False, True])
@pytest.mark.parametrize('model_stop', [False, True])
@pytest.mark.parametrize('tesla_blended', [False, True])
def test_planner_uses_current_mpc_or_model_stop_without_early_override(mode, mpc_stop, model_stop, tesla_blended):
  path = Path(__file__).resolve().parents[1] / 'lib/longitudinal_planner.py'
  tree = ast.parse(path.read_text(encoding='utf-8'))
  update = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'update')
  selection = next(n for n in ast.walk(update) if isinstance(n, ast.If)
                   and any(isinstance(x, ast.Assign) and any(ast.unparse(t) == 'self.output_should_stop' for t in x.targets)
                           for x in n.body))
  state = SimpleNamespace(mpc=SimpleNamespace(mode=mode), tesla_traffic_blended=tesla_blended)
  ns = {'self': state, 'output_should_stop_mpc': mpc_stop, 'output_should_stop_e2e': model_stop,
        'output_a_target_mpc': -.3, 'output_a_target_e2e': -.5, 'output_a_target_base': -.3,
        'output_v_target_mpc': .6, 'output_v_target_now_e2e': .4}
  # This unit boundary is the MPC/model selection itself. The remaining update
  # contains independently tested signal/coasting/departure hooks and requires
  # a complete planner fixture; do not execute an unbounded suffix of update.
  exec(compile(ast.Module(body=[selection], type_ignores=[]), str(path), 'exec'), ns)
  direct_mpc = mode == 'acc' and not tesla_blended
  assert state.output_should_stop == (mpc_stop if direct_mpc else mpc_stop or model_stop)
  assert ns['output_a_target'] == (-.3 if direct_mpc else -.5)
  assert ns['output_v_target_now'] == (.6 if direct_mpc else .4)


@pytest.mark.parametrize('selected,source,matching,delta,invalid,vision,expected', [
  (True, 'usbGpu', True, 50_000_000, None, True, True),
  (False, 'usbGpu', True, 0, None, True, False),
  (True, 'internal', True, 0, None, True, False),
  (True, 'usbGpu', False, 0, None, True, False),
  (True, 'usbGpu', True, 150_000_001, None, True, False),
  (True, 'usbGpu', True, 0, 'modelV2', True, False),
  (True, 'usbGpu', True, 0, 'radarState', False, False),
  (True, 'usbGpu', True, 0, 'radarState', True, True),
])
def test_controlsd_publishes_new_longitudinal_state_in_same_cycle(selected, source, matching, delta, invalid, vision, expected):
  from openpilot.common import sunny_models
  path = Path(__file__).resolve().parents[1] / 'controlsd.py'
  tree = ast.parse(path.read_text(encoding='utf-8'))
  method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                and any(isinstance(x, ast.Assign) and isinstance(x.value, ast.Call)
                        and ast.unparse(x.value.func) == 'self.LoC.update' for x in n.body))
  start = next(i for i, n in enumerate(method.body) if isinstance(n, ast.Assign)
               and ast.unparse(n.targets[0]) == 'model_stop')
  end = next(i for i in range(start, len(method.body)) if isinstance(method.body[i], ast.Assign)
             and any(ast.unparse(t) == 'actuators.accel' for t in method.body[i].targets))
  control = SimpleNamespace(long_control_state='pid')
  def update(*args, model_stop):
    assert model_stop is expected
    control.long_control_state = 'stopping'
    return -.5, -.5, 0.
  control.update = update
  actuators = SimpleNamespace(longControlState='pid')
  sm = SimpleNamespace(logMonoTime={'modelV2': 1_000_000_000 + delta}, all_checks=lambda services: invalid not in services)
  ns = {'self': SimpleNamespace(LoC=control, lat2v2_selected=selected, sm=sm), 'CC': SimpleNamespace(longActive=True),
        'control_leads': None, 'CS': None, 'long_plan': SimpleNamespace(modelMonoTime=1_000_000_000), 'vision_only': vision,
        'model_v2': SimpleNamespace(actionModelSource=source, actionModelId=sunny_models.ETCW if matching else 'different'),
        'sunny_models': sunny_models, 'pid_accel_limits': None, 't_since_plan': 0., 'actuators': actuators}
  exec(compile(ast.Module(body=method.body[start:end+1], type_ignores=[]), str(path), 'exec'), ns)
  assert actuators.longControlState == 'stopping'
  assert actuators.accel == -.5
