from types import SimpleNamespace as NS

import pytest

from openpilot.cereal import log
from openpilot.selfdrive.controls.lib.autospeed import AccelBoost, Autospeed, get_cruise_accel


def scene(accel, stop=False, yaw=0., ahead=2.):
  return NS(action=NS(desiredAcceleration=accel, shouldStop=stop), position=NS(x=[(30. + ahead) * 10.], t=[10.]),
            velocity=NS(x=[30.]), orientationRate=NS(z=[yaw]))


@pytest.mark.parametrize('mpc,model,source,expected', [
  (-2., -1., 'lead0', -2.), (1., -1.5, 'e2e', -1.5), (1., 1., 'cruise', .036),
])
def test_most_restrictive_candidate(mpc, model, source, expected):
  result = Autospeed(.05).update(scene(model), 0., 0, 31., 35., 0., mpc, 'lead0', False)
  assert result[0] == pytest.approx(expected)
  assert result[1:] == (source, False)


def test_stop_survives_other_winning_source_and_curve_reset():
  control = Autospeed(.05)
  model = scene(0., True, .2)
  model.position.t = [1.]
  accel, source, stop = control.update(model, 0., 3, 30., 35., 0., -2., 'lead1', False)
  assert (accel, source, stop) == (-2., 'lead1', True)
  assert control.curve.accel_offset < 0.
  control.reset(.2)
  assert control.curve.accel_offset == 0. and control.a_cruise == .2


def test_speed_ceiling_and_more_relaxed_gap():
  control = Autospeed(.05)
  for _ in range(100):
    accel, source, stop = control.update(scene(.5), 0., log.LongitudinalPersonality.moreRelaxed, 30., 25., 0., 1., 'lead0', False)
  assert (accel, source, stop) == (-.5, 'cruise', False)


@pytest.mark.parametrize('personality,limit', [
  (log.LongitudinalPersonality.aggressive, .9), (log.LongitudinalPersonality.standard, .7),
  (log.LongitudinalPersonality.relaxed, .5), (log.LongitudinalPersonality.moreRelaxed, .5),
])
def test_personality_boost_when_plan_runs_ahead(personality, limit):
  adjust = AccelBoost(.05)
  model = scene(.5)
  for _ in range(300):
    result = adjust.update(model, 30., personality, .5, eligible=True)
  assert result == pytest.approx(limit)
  for _ in range(100):
    result = adjust.update(scene(.5, ahead=-1.), 30., personality, .5, eligible=True)
  assert result == .5


@pytest.mark.parametrize('reason', ['curve', 'stop', 'braking', 'missing', 'mismatch', 'zero_time', 'nan', 'inf'])
def test_boost_drops_on_first_ineligible_frame(reason):
  adjust = AccelBoost(.05)
  person = log.LongitudinalPersonality.aggressive
  model = scene(.5)
  for _ in range(30):
    assert adjust.update(model, 30., person, .5, eligible=True) > .5
  model.action.shouldStop = reason == 'stop'
  if reason == 'missing':
    model.position.x = []
  elif reason == 'mismatch':
    model.position.t.append(11.)
  elif reason == 'zero_time':
    model.position.t[-1] = 0.
  elif reason in ('nan', 'inf'):
    model.position.x[-1] = float(reason)
  accel = -.1 if reason == 'braking' else .5
  assert adjust.update(model, 30., person, accel, eligible=reason != 'curve') == accel
  assert adjust.bias.x == 0. and not adjust.plan_ahead.initialized


def test_cruise_protection_supersedes_scene_and_force_decel():
  normal = forced = 0.
  for _ in range(140):
    normal = get_cruise_accel(0., 25., normal, normal, .05)
    forced = get_cruise_accel(0., 25., forced, forced, .05, force_decel=True)
  assert (normal, forced) == (-.5, -1.2)
  assert get_cruise_accel(24., 25., .4, -.4, .05) == pytest.approx(-.44)


def test_carrot_force_decel_rejects_boost_and_keeps_lower_mpc():
  control = Autospeed(.05)
  for _ in range(60):
    result = control.update(scene(1.), 0., 0, 30., 35., 0., 1., 'lead0', False, force_decel=True)
  assert result == (-1.2, 'cruise', False)
  assert control.boost.bias.x == 0.
  assert control.update(scene(1.), 0., 0, 30., 35., 0., -2., 'lead0', True, force_decel=True) == (-2., 'lead0', True)
