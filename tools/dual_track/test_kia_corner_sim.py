import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from . import kia_corner_sim as sim


@pytest.mark.parametrize('kind', ['straight', 'gentle', 'highway'])
def test_outside_tightening_bends(kind):
  course = sim.synthetic(kind)
  baseline = sim.simulate(course, sim.RESPONSES[1], 'fixed')
  np.testing.assert_array_equal(sim.simulate(course, sim.RESPONSES[1], 'combined'), baseline)


@pytest.mark.parametrize('response', sim.RESPONSES)
def test_symmetry_and_response_bounds(response):
  right = sim.simulate(sim.synthetic('tight'), response, 'combined')
  left = sim.simulate(sim.synthetic('tight', -1), response, 'combined')
  np.testing.assert_allclose(left, right * np.array([1, -1, 1, 1, -1, 1, 1]))
  _, wheel, _, accel, extra, _, t = right.T
  assert np.max(abs(np.diff(wheel)) / np.diff(t)) <= response.slew + 1e-8
  assert np.max(abs(np.diff(accel)) / np.diff(t)) <= 1.5 + 1e-8
  assert 0. < np.max(abs(extra)) <= 5.
  assert extra[-1] == 0.


def test_stock_speed_and_manual_trace():
  course = sim.synthetic('tight', angle=True, stock=True)
  course.speed[:] = np.linspace(10., 7., len(course.speed))
  ref = sim.simulate(course, sim.RESPONSES[1], 'fixed')
  candidate = sim.simulate(course, sim.RESPONSES[1], 'combined')
  np.testing.assert_array_equal(candidate[:, [0, 2, 3, 5]], ref[:, [0, 2, 3, 5]])
  assert sim.metrics(course, candidate)['peak_decel'] is None


def test_return_is_not_inferred_from_incomplete_approach():
  course = sim.synthetic('tight')
  course.demand[:] = np.maximum.accumulate(course.demand)
  history = sim.simulate(course, sim.RESPONSES[0], 'combined')
  assert sim.metrics(course, history)['return_rms_deg'] is None


def test_recorded_stations_are_consumed_once(monkeypatch):
  course = sim.synthetic('tight')
  stations = slice(None, None, 2)
  course.distance = course.distance[stations]
  course.demand = course.demand[stations]
  course.speed = course.speed[stations]
  models = [sim.forecast(course, s, 8., i, course.demand[i]) for i, s in enumerate(course.distance)]
  course.forecasts = models
  seen = []
  original = sim.forecast

  def observe(*args):
    m = original(*args)
    seen.append(m.frameId)
    return m

  monkeypatch.setattr(sim, 'forecast', observe)
  result = sim.simulate(course, sim.RESPONSES[1], 'combined')
  assert seen == list(range(len(models)))
  np.testing.assert_array_equal(result[:, 0], course.distance)
  assert np.ptp(np.diff(result[:, -1])) > .001


def test_invalid_data_excluded(monkeypatch):
  with pytest.raises(ValueError, match='invalid time'):
    sim.recorded(None, math.nan, 42.)
  monkeypatch.setattr(sim, 'samples', lambda _: [(1., False, (NS(), NS(), NS(), None, NS(enabled=False), NS(), NS()))])
  with pytest.raises(ValueError, match='continuous'):
    sim.recorded(None, 1., 2.)


def test_isolate_changes():
  course = sim.synthetic('medium')
  fixed = sim.simulate(course, sim.RESPONSES[1], 'fixed')
  speed = sim.simulate(course, sim.RESPONSES[1], 'speed')
  timing = sim.simulate(course, sim.RESPONSES[1], 'timing')
  assert not speed[:, 4].any()
  np.testing.assert_array_equal(timing[:, [0, 2, 3]], fixed[:, [0, 2, 3]])
  assert not np.array_equal(fixed[:, 1], timing[:, 1])


@pytest.mark.parametrize('seed,index', [(617, 36)] + [(2819, i) for i in (4, 12, 17, 34, 36, 38, 45)])
def test_mild_bend_preserves_cruise(seed, index):
  course, response = list(sim.stress_cases(seed))[index]
  assert course.automatic
  fixed = sim.simulate(course, response, 'fixed')
  revised = sim.simulate(course, response, 'combined')
  assert np.ptp(fixed[:, 5]) == 0.
  np.testing.assert_array_equal(revised[:, [2, 3, 5]], fixed[:, [2, 3, 5]])


@pytest.mark.parametrize('seed,index', [(2819, 1), (9108, 2), (9113, 8)])
def test_early_preparation_lowers_peak_deceleration(seed, index):
  course, response = list(sim.stress_cases(seed))[index]
  fixed = sim.simulate(course, response, 'fixed')
  revised = sim.simulate(course, response, 'combined')
  assert min(fixed[:, 3]) < min(revised[:, 3]) < 0.
  assert revised[revised[:, 3] < 0., 0][0] < fixed[fixed[:, 3] < 0., 0][0]
  assert revised[-1, 5] == pytest.approx(fixed[-1, 5])


def test_original_slowdown_still_available():
  course = sim.synthetic('tight')
  revised = sim.simulate(course, sim.RESPONSES[0], 'combined')
  assert min(np.diff(revised[:, 5])) < -.45 * sim.DT
  assert np.max(np.abs(revised[:, 4])) <= 5.


@pytest.mark.parametrize('side', [-1., 1.])
def test_return_requires_continuous_same_direction_easing(side):
  course = sim.synthetic('tight', side)
  md = sim.forecast(course, 49., 7., 122, side * .035)
  desired, wheel = -60. * side, -100. * side
  prior = [-69. * side, -66. * side, -63. * side]
  release = sim.return_preview(md, desired, wheel, prior, 0., sim.DT)
  assert release * desired < 0.
  assert abs(release) <= 15. * sim.DT
  assert desired * (desired + release) > 0.
  assert sim.return_preview(md, desired, wheel, prior[::-1], 0., sim.DT) == 0.
  assert sim.return_preview(md, desired, -wheel, prior, 0., sim.DT) == 0.
  assert sim.return_preview(md, desired, desired, prior, 0., sim.DT) == 0.
  md.orientationRate.z[6] *= -1
  assert sim.return_preview(md, desired, wheel, prior, 0., sim.DT) == 0.


def test_release_only_after_bend_and_before_center():
  course = sim.synthetic('tight')
  history = sim.simulate(course, sim.RESPONSES[1], 'combined')
  k = np.interp(history[:, 0], course.distance, course.demand)
  target = np.array([sim.wheel_angle(course.cp, v) for v in k])
  extra = history[:, 4]
  release = target * extra < 0.
  assert np.any(release)
  assert np.all(history[release, 0] > 43.)
  assert np.all(abs(extra[release]) <= .1 * abs(target[release]))
  assert np.all(extra[history[:, 0] >= 60.] == 0.)
