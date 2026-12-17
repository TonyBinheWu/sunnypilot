import ast
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.modeld.constants import ModelConstants
from .kia_corner import KiaCorner, MAX_EXTRA_TIME, PLATFORMS
from .kia_corner_replay import replay, samples


def frame(i, name='KIA_EV6', angle=False, side=-1, speed=10., rate=10.):
  times = ModelConstants.T_IDXS
  cp = NS(brand='hyundai', carFingerprint=name, flags=0, notCar=False, dashcamOnly=False, wheelbase=2.9, steerRatio=15.,
          minSteerSpeed=-1., openpilotLongitudinalControl=True, steerControlType='angle' if angle else 'torque')
  wheel = 10. + rate * i * .05
  cs = NS(vEgo=speed, aEgo=0., steeringAngleDeg=-side * wheel, steeringPressed=False, gasPressed=False, brakePressed=False,
          gearShifter='drive', canValid=True, canTimeout=False, steerFaultTemporary=False, steerFaultPermanent=False,
          leftBlinker=False, rightBlinker=False, standstill=False)
  cc = NS(latActive=True, longActive=True, actuators=NS(steeringAngleDeg=-side * (24. + i)))
  co = NS(steeringAngleDeg=-side * 20., torqueOutputCan=130., torque=-side * .5)
  ct = NS(desiredCurvature=side * .011, curvature=side * .006)
  model = NS(frameId=i, actionModelId='test', actionModelSource='usbGpu', meta=NS(laneChangeState='off', desire='none'),
             position=NS(x=[speed * t for t in times], y=[0.] * len(times), z=[0.] * len(times)),
             velocity=NS(x=[speed] * len(times)), action=NS(desiredCurvature=ct.desiredCurvature),
             orientationRate=NS(z=[side * speed * min(.019, .011 + .004 * t) for t in times]))
  return i * .05, cp, cs, cc, co, ct, model, True


def run(policy, n=11, **kwargs):
  for i in range(n):
    result = policy.update(*frame(i, **kwargs), fresh=True)
  return result


class TestKiaCorner:
  def test_catalog_and_symmetry(self):
    root = Path(__file__).resolve().parents[2]
    tree = ast.parse((root / 'opendbc_repo/opendbc/car/hyundai/values.py').read_text(encoding='utf8'))
    platforms = {s.targets[0].id for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'CAR'
                 for s in node.body if isinstance(s, ast.Assign) and isinstance(s.targets[0], ast.Name)
                 and s.targets[0].id.startswith('KIA_')}
    assert platforms == PLATFORMS
    for name in platforms:
      for angle in (False, True):  # interface coverage, not a claim both exist on each trim
        left = run(KiaCorner(), name=name, angle=angle)
        assert left == run(KiaCorner(), name=name, angle=angle, side=1)
        assert left.adaptive < left.fixed
        assert left.earlier > 0.
        assert left.earlier <= MAX_EXTRA_TIME
        assert left.entry_in >= 0.
        assert left.adaptive >= 5.

  def test_following_and_wheel_rate(self):
    policy = KiaCorner()
    for i in range(12):
      args = frame(i)
      args[5].curvature = args[5].desiredCurvature
      args[2].steeringAngleDeg = args[3].actuators.steeringAngleDeg
      result = policy.update(*args, fresh=True)
    assert result.fixed == result.adaptive
    assert result.earlier == 0.
    slow = run(KiaCorner(), rate=10.)
    fast = run(KiaCorner(), rate=35.)
    assert slow.adaptive < fast.adaptive
    assert slow.earlier > fast.earlier

  def test_reject_and_requalify(self):
    for idx, field, value in [(1, 'carFingerprint', 'OTHER'), (1, 'dashcamOnly', True), (1, 'minSteerSpeed', 14.),
                              (1, 'steerRatio', 0.), (2, 'steeringPressed', True), (2, 'canValid', False),
                              (2, 'canTimeout', True), (2, 'steerFaultTemporary', True), (2, 'standstill', True),
                              (2, 'brakePressed', True), (2, 'gearShifter', 'reverse'), (2, 'rightBlinker', True),
                              (2, 'vEgo', 25.), (3, 'latActive', False), (4, 'torque', -.1),
                              (5, 'curvature', float('nan')), (6, 'frameId', 10)]:
      policy = KiaCorner()
      run(policy)
      args = frame(11)
      setattr(args[idx], field, value)
      assert policy.update(*args, fresh=True).adaptive is None
      assert policy.update(*frame(12), fresh=True).reason == 'qualifying'

  def test_invalid_preview_and_turn_changes(self):
    for condition in ('stale', 'lane_change', 'reverse', 'gap', 'spike', 'opposite', 'model_change', 'unwind', 'invalid'):
      policy = KiaCorner()
      run(policy)
      args = frame(11)
      md = args[6]
      if condition == 'lane_change':
        md.meta.laneChangeState = 'laneChangeStarting'
      elif condition == 'reverse':
        md.orientationRate.z[10] *= -1
      elif condition == 'gap':
        md.frameId += 1
      elif condition == 'spike':
        md.orientationRate.z = [0.] * 33
        md.orientationRate.z[10] = -.8
      elif condition == 'opposite':
        args = frame(11, side=1)
      elif condition == 'model_change':
        md.actionModelId = 'second'
      elif condition == 'unwind':
        args[5].desiredCurvature *= .7
      elif condition == 'invalid':
        md.position.x[6] = float('nan')
      assert policy.update(*args, fresh=condition != 'stale').entry_in is None

  def test_authority_isolation(self):
    for stock, pedal, active in ((True, False, True), (False, True, True), (False, False, False)):
      policy = KiaCorner()
      for i in range(11):
        args = frame(i)
        args[1].openpilotLongitudinalControl = not stock
        args[2].gasPressed = pedal
        args[3].longActive = active
        result = policy.update(*args, fresh=True)
      assert not result.longitudinal
      assert result.prepare_speed is None
      assert policy.update(*frame(11), fresh=True).reason == 'qualifying'

  @pytest.mark.parametrize('angle', [False, True])
  @pytest.mark.parametrize('side', [-1, 1])
  def test_deceleration_confirmation_and_rate(self, angle, side):
    constant, slowing = KiaCorner(), KiaCorner()
    speeds = []
    for i in range(11):
      args = frame(i, side=side, angle=angle, speed=11.)
      speeds.append(constant.update(*args, fresh=True).prepare_speed)
      args[2].aEgo = -1.5
      assert slowing.update(*args, fresh=True).prepare_speed is None
    assert all(s is None for s in speeds[:8])
    previous = 11.
    for speed in speeds[8:]:
      assert speed is not None and 0. < previous - speed <= .45 * .05 + 1e-10
      previous = speed

  def test_earlier_entry_does_not_require_braking(self):
    mild = run(KiaCorner(), speed=10.)
    assert mild.earlier > 0.
    assert mild.adaptive >= 10.
    assert mild.prepare_speed is None

  def test_small_speed_gap_tapers(self):
    policy = KiaCorner()
    first = run(policy, n=9, speed=10.7)
    second = policy.update(*frame(9, speed=10.7), fresh=True)
    assert 0. < first.prepare_speed - second.prepare_speed < 10.7 - first.prepare_speed < .45 * .05

  def test_minimum_speed_and_bad_geometry(self):
    for name in ('KIA_NIRO_PHEV', 'KIA_OPTIMA_G4'):
      args = frame(1, name=name)
      args[1].minSteerSpeed = 14.3
      assert KiaCorner().update(*args, fresh=True).reason == 'speed'

  def test_recovery_and_single_frame_shortfall(self):
    policy = KiaCorner()
    assert run(policy, speed=11.).prepare_speed is not None
    args = frame(11, speed=11.)
    args[5].curvature = args[5].desiredCurvature
    assert policy.update(*args, fresh=True).prepare_speed is None
    assert policy.update(*frame(12, speed=11.), fresh=True).prepare_speed is None

  def test_stale_capture(self):
    items = [NS(which=lambda k=k: k, logMonoTime=190_000_000, valid=True, **{k: None})
             for k in ('carControl', 'carOutput', 'controlsState', 'selfdriveState', 'carState')]
    items += [NS(which=lambda: 'carParams', valid=True, carParams=frame(0)[1]),
              NS(which=lambda: 'modelV2', logMonoTime=200_000_000, valid=True, modelV2=NS(timestampEof=1))]
    assert not next(samples(items))[1]

  def test_replay_does_not_use_future_state(self):
    def event(k, t):
      return NS(logMonoTime=t, valid=True, which=lambda: k, **{k: NS(timestampEof=t) if k == 'modelV2' else t})
    records = [event(k, 0) for k in ('carControl', 'carOutput', 'controlsState', 'selfdriveState', 'carState')]
    records += [event('carState', 70_000_000), event('modelV2', 50_000_000), event('modelV2', 200_000_000)]
    records.append(NS(which=lambda: 'carParams', valid=True, carParams=frame(0)[1]))
    first, second = list(samples(records))
    assert first[1]
    assert first[2][0] == 0
    assert not second[1]
    records.append(NS(which=lambda: 'carParams', valid=True, carParams=frame(1, name='KIA_EV9')[1]))
    with pytest.raises(ValueError):
      list(samples(records))
    with pytest.raises(ValueError):
      replay([])
