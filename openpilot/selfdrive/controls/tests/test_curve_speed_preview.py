from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib.curve_speed import CurveSpeed


def path(times, lateral):
  return NS(position=NS(t=times), velocity=NS(x=[20.] * len(times)), orientationRate=NS(z=[a / 20. for a in lateral]))


@pytest.mark.parametrize('sign', [-1., 1.])
def test_sustained_near_bend_uses_proportional_correction_and_bounded_jerk(sign):
  curve = CurveSpeed(.05)
  m = path([.5, 1., 1.5], [sign * 2.4] * 3)
  assert curve.update(m, 0.) == pytest.approx(-.025)
  for _ in range(20):
    curve.update(m, 0.)
  assert curve.accel_offset == pytest.approx(-.25)
  assert curve.update(path([.5, 1.], [0., 0.]), 0.) == pytest.approx(-.225)
  assert curve.update(m, 0., enabled=False) == 0.


@pytest.mark.parametrize('times,lateral,roll', [
  ([1., 2.], [0., 2.7], 0.), ([1., 2.], [-2.7, 2.7], 0.), ([1., 1.], [2.7, 2.7], 0.),
  ([1., 3.], [2.7, 2.7], 0.), ([4., 5.], [2.7, 2.7], 0.), ([1., 1.5], [0., 0.], .25),
  ([1., 1.5], [2.7, 2.7], .1), ([1., 1.5], [2.7, float('nan')], 0.), ([6., 7.], [4., 4.], 0.),
])
def test_moderate_isolated_or_unreliable_bend_does_not_request_earlier_braking(times, lateral, roll):
  assert CurveSpeed(.05).update(path(times, lateral), roll) == 0.


def test_strong_bend_retains_full_six_second_preview():
  curve = CurveSpeed(.05)
  for _ in range(30):
    curve.update(path([5.5], [-3.]), 0.)
  assert curve.accel_offset == -.5
