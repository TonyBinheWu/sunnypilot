import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.cereal import log
from openpilot.selfdrive.controls.lib import smart_curves as module
from openpilot.selfdrive.controls.lib import upstream_planner
from openpilot.selfdrive.controls.tests.test_sunny_planner import inputs

T = [10 * (i / 32) ** 2 for i in range(33)]


def planner_and_inputs(monkeypatch, *on, source='internal', speed=25.):
  monkeypatch.setattr(upstream_planner, 'Params', lambda: NS(get_bool=lambda key: key in on))
  cp = NS(openpilotLongitudinalControl=True, longitudinalActuatorDelay=.2, visionPlannerSetup='alpha', carFingerprint='KIA_EV6',
          steerRatio=15., wheelbase=2.9, radarUnavailable=True)
  sm = inputs()
  model, cs = sm['modelV2'], sm['carState']
  model.actionModelSource = source
  model.action.desiredAcceleration, model.action.shouldStop = .3, False
  model.position.t = T
  cs.vEgo, cs.vCruise, cs.vCluRatio, cs.steeringAngleDeg = speed, speed * 3.6, 1., 0.
  sm['controlsState'].curvature = 0.
  sm['liveParameters'].angleOffsetDeg = 0.
  sm['selfdriveState'].experimentalMode = True
  sm['carrotMan'].routeCurveKph = 0.
  return upstream_planner.LongitudinalPlanner(cp, init_v=speed, sunny=True), sm


def drive(planner, sm, radius, distance, seconds=14):
  """A bend of 90 degrees ahead. The model sees it but asks for nothing."""
  model, cs, length, speeds = sm['modelV2'], sm['carState'], radius * math.pi / 2, []
  place = -distance
  for _ in range(int(seconds / planner.dt)):
    at = place + cs.vEgo * np.array(T)
    model.position.x = (at - place).tolist()
    model.velocity.x = [float(cs.vEgo)] * 33
    model.orientationRate.z = np.where((at >= 0) & (at < length), cs.vEgo / radius, 0.).tolist()
    sm['controlsState'].curvature = 1 / radius if 0 <= place < length else 0.
    planner.update(sm)
    cs.aEgo = planner.output_a_target
    cs.vEgo = float(cs.vEgo + cs.aEgo * planner.dt)
    place += cs.vEgo * planner.dt
    speeds.append((place, cs.vEgo, cs.aEgo, planner.speed_reason))
  return speeds


def test_vision_part_slows_down_before_the_bend(monkeypatch):
  plain = drive(*planner_and_inputs(monkeypatch), 120., 220.)
  slowed = drive(*planner_and_inputs(monkeypatch, 'SunnyVisionCurve'), 120., 220.)
  entry = lambda rows: next(v for place, v, *_ in rows if place >= 0)  # noqa: E731
  assert entry(slowed) < entry(plain) - 1.5
  assert min(a for _, _, a, _ in slowed) >= module.MIN_ACCEL - .51  # the model's own curve offset may add to it
  assert any(reason == 'e2eCurve' for *_, reason in slowed)
  steps = np.abs(np.diff([a for _, _, a, _ in slowed]))
  assert steps.max() < .1  # no jolt, neither at the start nor at the end


@pytest.mark.parametrize('source', ['usbGpu', 'jetlink', 'unknown'])
def test_only_the_small_model_gets_it(monkeypatch, source):
  on = drive(*planner_and_inputs(monkeypatch, 'SunnyVisionCurve', 'SunnyMapCurve', source=source), 120., 220.)
  off = drive(*planner_and_inputs(monkeypatch, source=source), 120., 220.)
  assert [row[1] for row in on] == [row[1] for row in off]
  planner, sm = planner_and_inputs(monkeypatch, 'SunnyMapCurve', source=source)
  sm['carrotMan'].routeCurveKph = 50.
  sm['modelV2'].velocity.x, sm['modelV2'].orientationRate.z = [25.] * 33, [0.] * 33
  planner.update(sm)
  assert planner.speed_reason != 'mapCurve'


def test_map_part_follows_the_allowed_speed(monkeypatch):
  planner, sm = planner_and_inputs(monkeypatch, 'SunnyMapCurve')
  model, cs, road = sm['modelV2'], sm['carState'], sm['carrotMan']
  model.velocity.x, model.orientationRate.z, model.position.x = [25.] * 33, [0.] * 33, [25. * t for t in T]
  bend, left = 11., 350.
  while left > 0:
    road.routeCurveKph = 3.6 * math.sqrt(bend ** 2 + 2 * .8 * max(0., left - bend))
    planner.update(sm)
    cs.aEgo = planner.output_a_target
    cs.vEgo += cs.aEgo * planner.dt
    left -= cs.vEgo * planner.dt
    assert cs.aEgo >= module.MIN_ACCEL - 1e-6
  assert cs.vEgo == pytest.approx(bend, abs=1.2) and planner.speed_reason == 'mapCurve'
  road.positionFixMonoTime = 1  # position lost: the driver's speed again
  for _ in range(100):
    planner.update(sm)
  assert planner.output_a_target > 0.


def test_driver_and_damaged_predictions_end_it():
  curves = module.SmartCurves(.05)
  model = log.ModelDataV2.new_message()
  model.actionModelSource = 'internal'
  model.velocity.x, model.orientationRate.z = [25.] * 3, [.12] * 3
  sm = {'modelV2': model, 'carState': NS(vEgo=25.), 'controlsState': NS(curvature=0.)}
  ask = lambda **k: curves.update(sm, 0., **({'vision': True, 'map_cap': None, 'enabled': True} | k))  # noqa: E731
  for _ in range(40):
    result = ask()
  assert result[0] == pytest.approx(module.MIN_ACCEL) and result[1] == 'e2eCurve'
  assert ask(enabled=False) is None and curves.vision.state == 'enabled'
  ask()
  model.orientationRate.z = [float('nan')] * 3
  for _ in range(60):
    result = ask()
  assert result is None
  assert ask(vision=False) is None


def test_slow_cars_are_left_alone():
  vision = module.VisionCurve()
  assert vision.update(5., .3, [5.] * 3, [1.] * 3) is None
  assert vision.update(20., 0., [], []) is None
