import json
import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.navigation import road_ahead as module
from openpilot.selfdrive.navigation.scene_world import CIRCUMFERENCE, TILES, tile_position

LAT, LON = 24.1, 120.6


def way(points, kind='primary', link=False, forward=True, backward=False):
  """Points in metres east and north of the car."""
  metres = CIRCUMFERENCE * math.cos(math.radians(LAT)) / TILES
  points = np.array(points, dtype=float) * (1, -1) / metres + tile_position(LAT, LON)
  return points, points.min(axis=0), points.max(axis=0), kind, link, forward, backward


def arc(radius, start=200., angle=math.pi / 2, side=1):
  """North for a while, then a bend."""
  a = np.linspace(0, angle, 30)
  return [(0, -50), (0, start)] + [(side * radius * (1 - math.cos(x)), start + radius * math.sin(x)) for x in a[1:]]


def road(*ways):
  return module.RoadAhead(lambda x, y, now: NS(ways=ways) if (x, y) == tuple(map(math.floor, tile_position(LAT, LON))) else None)


@pytest.mark.parametrize('radius,side', [(60, 1), (150, -1)])
def test_bend_is_found_where_it_is(radius, side):
  rows = road(way(arc(radius, side=side))).update(LAT, LON, 0., 0.)
  sharp = [d for d, k in rows if k > .8 / radius]
  assert max(k for _, k in rows) == pytest.approx(1 / radius, rel=.1)
  assert 180 <= sharp[0] <= 225
  assert all(k < 1e-3 for d, k in rows if d < 150)


def test_motorway_drawn_with_long_pieces_keeps_its_radius():
  """The geometry of Freeway 1 near Hukou: an arc of 800 m with corners 100 m apart, and one short piece."""
  angles = np.arange(0, .7, .125)
  points = [(800 * (1 - math.cos(a)), 800 * math.sin(a)) for a in angles]
  points.insert(3, (points[2][0] + 1.5, points[2][1] + 4))
  rows = road(way([(0, -300)] + points, 'motorway')).update(LAT, LON, 0., 0.)
  assert rows and 1 / max(k for _, k in rows) > 500
  assert module.speed_cap(rows, 0., 110 / 3.6) is None or module.speed_cap(rows, 0., 110 / 3.6) > 110 / 3.6


def test_road_goes_on_in_the_next_piece_and_not_into_a_side_street():
  bend = arc(80.)
  side_street = way([(0, 100), (150, 100)], 'residential', backward=True)
  rows = road(way(bend[:2]), way(bend[1:]), side_street).update(LAT, LON, 0., 0.)
  assert max(k for _, k in rows) == pytest.approx(1 / 80, rel=.1)


def test_a_fork_or_the_wrong_direction_ends_the_known_road():
  left, right = way([(0, 200), (-60, 500)]), way([(0, 200), (60, 500)])
  finder = road(way([(0, -50), (0, 200)]), left, right)
  finder.update(LAT, LON, 0., 0.)
  assert finder.path[-1] == pytest.approx([200, 0], abs=.1)
  assert road(way(arc(60.))).update(LAT, LON, math.pi, 0.) == []  # one-way against us
  assert road(way(arc(60.))).update(LAT, LON, math.pi / 2, 0.) == []


def test_exit_ramp_is_not_followed():
  ramp = way([(0, 200), (10, 260), (60, 300), (120, 300)], link=True)
  finder = road(way([(0, -50), (0, 200)], 'motorway'), way([(0, 200), (0, 800)], 'motorway'), ramp)
  assert all(k < 1e-3 for _, k in finder.update(LAT, LON, 0., 0.)) and finder.path[-1][0] > 550


def test_unclear_road_is_no_road_until_it_was_known():
  viaduct, below = way([(3, -300), (3, 800)], 'motorway'), way([(-1, y) for y in (-300, 200)] + [(-60, 260), (-200, 260)])
  assert road(viaduct, below).update(LAT, LON, 0., 0.) == []
  known = road(viaduct)
  known.update(LAT, LON, 0., 0.)
  known.tile = road(viaduct, below).tile
  rows = known.update(LAT, LON, 0., 1.)
  assert rows == [] and known.path[-1] == pytest.approx([800, 3], abs=.1)  # stays on the viaduct, which is straight


def test_speed_allows_a_gentle_slowdown_to_the_bend():
  rows = [[300., 1 / 60]]
  bend = math.sqrt(2 * 60)
  assert module.speed_cap(rows, 300., 20.) == pytest.approx(bend, abs=.1)
  far, near = module.speed_cap(rows, 0., 30.), module.speed_cap(rows, 200., 30.)
  assert far > near > bend
  assert far ** 2 - bend ** 2 == pytest.approx(2 * module.DECEL * (300 - bend))
  assert module.speed_cap(rows, 320., 20.) is None and module.speed_cap([[50., 0.]], 0., 20.) is None
  assert module.speed_cap([[0., 1.]], 0., 3.) == pytest.approx(module.MIN_SPEED)


def test_old_or_damaged_data_is_no_data(tmp_path):
  path = tmp_path / 'road.json'
  reader = module.RoadReader(path)
  assert reader.cap_kph(20., 10.) == 0.
  path.write_text(json.dumps({'time': 10., 'bends': [[40., 1 / 50]]}))
  assert reader.cap_kph(20., 11.) == pytest.approx(module.speed_cap([[40., 1 / 50]], 20., 20.) * 3.6)
  assert reader.cap_kph(20., 13.5) == 0. and reader.cap_kph(math.nan, 11.) == 0.
  path.write_text('{')
  assert module.RoadReader(path).cap_kph(20., 11.) == 0.
