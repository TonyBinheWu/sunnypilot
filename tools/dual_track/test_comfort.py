import pytest

from .comfort import compare, profile


@pytest.mark.parametrize('start,end', [(0., 5.), (5., 0.), (10., 3.), (8., 8.)])
def test_monotone_endpoints_and_no_overshoot(start, end):
  values = list(profile(start, end, 4))
  assert [values[0].speed_mps, values[-1].speed_mps] == [start, end]
  assert all(p.acceleration == p.jerk == 0 for p in (values[0], values[-1]))
  assert all((b.speed_mps-a.speed_mps)*(end-start) >= 0 for a, b in zip(values, values[1:], strict=False))


def test_too_short_cut_in_cannot_be_relabelled_as_a_comfortable_stop():
  assert compare(10, 3, 3, 8)['exceeds_distance']
  assert compare(5, 0, 6, 18)['distance_m'] == 15
  for bad in (False, -1, 0, float('nan'), float('inf')):
    with pytest.raises(ValueError):
      list(profile(5, 0, bad))
