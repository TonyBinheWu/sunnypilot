import json
import math

import numpy as np
import pytest

from openpilot.selfdrive.navigation import road_facts as module
from openpilot.selfdrive.navigation.road_facts import BRIDGE, CAMERA, EXIT, LIMIT, PLACES, RAIL, ROUGH, ZEBRA, RoadFacts, row
from openpilot.selfdrive.navigation.road_signals import ANY, KINDS, METRES

LAT, LON = 25.04, 121.55
NORTH = np.array([(0., 0.), (300., 0.), (600., 0.)])
MOTORWAY = ('motorway', False)


def degrees(north, east):
  return round((LAT + north / METRES) * 1e5), round((LON + east / METRES / math.cos(math.radians(LAT))) * 1e5)


def facts(tmp_path, lines=(), dots=()):
  """lines: (sort, road, points in metres, value), dots: (north, east, sort, kinds, course, value)."""
  lines = lines or ((LIMIT, ('residential', False), ((5000, 0), (5100, 0)), 1),)
  points = np.array([degrees(*p) for _, _, row, _ in lines for p in row])
  dots = sorted((*degrees(n, e), what, sum(1 << KINDS.index(k) for k in kinds), ANY if course is None else course // 2, value)
                for n, e, what, kinds, course, value in dots or ((9000, 0, RAIL, ('primary',), None, 0),))
  lat, lon, what, kinds, course, value = np.array(dots).T
  np.savez(tmp_path / 'f.npz', line_lat=np.diff(points[:, 0], prepend=0), line_lon=np.diff(points[:, 1], prepend=0),
           line_size=[len(x[2]) for x in lines], line_what=np.array([x[0] for x in lines], np.uint8),
           line_road=np.array([KINDS.index(x[1][0]) * 2 + x[1][1] for x in lines], np.uint8), line_value=[x[3] for x in lines],
           lat=np.diff(lat, prepend=0), lon=lon, what=what.astype(np.uint8), kinds=kinds.astype(np.uint8), course=course.astype(np.uint8), value=value,
           place_lat=np.array([degrees(100, 0)[0]]), place_lon=np.array([degrees(0, 50)[1]]), place_kind=np.array([3]),
           exits=np.frombuffer(json.dumps(['', ['圓山', '0001', 500]], ensure_ascii=False).encode(), np.uint8))
  return RoadFacts(tmp_path / 'f.npz')


def test_exit_and_limit_of_the_motorway_we_are_on(tmp_path):
  data = facts(tmp_path, ((EXIT, MOTORWAY, ((-500, 0), (200, 3), (900, 0)), 1), (LIMIT, MOTORWAY, ((-900, 0), (2000, 0)), 100),
                          (LIMIT, ('trunk', False), ((-900, 2), (2000, 2)), 70)))
  found = data.ahead(LAT, LON, NORTH, MOTORWAY, ('motorway',))
  assert found['exit'] == [pytest.approx(900, abs=2), '圓山', ''] and found['limit'] == 100  # the lanes only count close to it
  near = data.ahead(LAT + 500 / METRES, LON, NORTH, MOTORWAY, ('motorway',))
  assert near['exit'] == [pytest.approx(400, abs=2), '圓山', '0001']
  against = data.ahead(LAT, LON, -NORTH, MOTORWAY, ('motorway',))
  assert against['exit'] is None and against['limit'] is None
  assert data.ahead(LAT, LON, NORTH, ('primary', False), ('primary',))['exit'] is None
  assert data.ahead(LAT, LON, None, None, ())['limit'] is None


def test_a_bridge_counts_on_it_and_before_it_but_not_below_it(tmp_path):
  data = facts(tmp_path, ((BRIDGE, MOTORWAY, ((-100, 0), (400, 0)), 1),))
  assert data.ahead(LAT, LON, NORTH, MOTORWAY, (), bridge=True)['bridge'] == [pytest.approx(-100, abs=2), pytest.approx(400, abs=2), 1]
  assert data.ahead(LAT, LON, NORTH, ('secondary', False), (), bridge=False)['bridge'] is None
  before = data.ahead(LAT - 180 / METRES, LON, NORTH, MOTORWAY, ())['bridge']
  assert before[:2] == [pytest.approx(80, abs=3), pytest.approx(580, abs=3)]


def test_points_on_our_road(tmp_path):
  road = ('primary',)
  data = facts(tmp_path, dots=((400, 15, CAMERA, road, None, 60), (420, 15, CAMERA, road, None, 0), (300, 15, CAMERA, road, 180, 50),  # for the others
                               (200, 0, RAIL, road, None, 0), (100, 0, ROUGH, ('secondary',), None, 0), (90, 0, ZEBRA, road, None, 0),
                               (140, 0, ZEBRA, road, None, 0), (50, 20, ZEBRA, road, None, 0)))
  found = data.ahead(LAT, LON, NORTH, ('primary', False), road, signals=(150.,))['points']
  assert [(kind, limit) for _, kind, limit in found] == [('zebra', 0), ('rail', 0), ('camera', 60)]
  assert [d for d, _, _ in found] == pytest.approx([90, 200, 400], abs=2)


def test_switches(tmp_path):
  from types import SimpleNamespace as NS
  data = facts(tmp_path, ((LIMIT, MOTORWAY, ((-900, 0), (2000, 0)), 100),), ((90, 0, ZEBRA, ('motorway',), None, 0), (200, 0, RAIL, ('motorway',), None, 0)))
  road = NS(highway=True, path=NORTH, road=MOTORWAY, kinds={'motorway'}, bridge=False)
  assert row(1., road, data, LAT, LON)['limit'] == 100
  less = row(1., road, data, LAT, LON, {'vision_map_limits', 'vision_map_crossings'})
  assert less['limit'] is None and [p[1] for p in less['points']] == ['rail']
  assert module.OFF == {'vision_map_exits', 'vision_map_bridges', 'vision_map_limits', 'vision_map_notices', 'vision_map_crossings'}


def test_the_file_of_taiwan(tmp_path):
  data = RoadFacts()
  assert data.known and module.DATA.stat().st_size < 600_000
  assert (data.what == EXIT).sum() > 800 and (data.what == BRIDGE).sum() > 5000 and len(data.exits) == (data.what == EXIT).sum() + 1
  assert all(len(row) == 3 and set(row[1]) <= set('012') for row in data.exits[1:])
  limits = data.value[data.what == LIMIT]
  assert limits.min() >= 20 and limits.max() <= 110
  assert {kind for *_, kind in data.around(25.0478, 121.5170, 1500)} & {'train', 'subway'} and set(data.places[2]) == set(range(len(PLACES)))
  empty = RoadFacts(tmp_path / 'none.npz')
  assert not empty.known and empty.around(LAT, LON, 700) == [] and empty.ahead(LAT, LON, NORTH, MOTORWAY, ())['exit'] is None


def test_lanes_of_a_real_motorway_and_in_the_row():
  import numpy as np
  from openpilot.selfdrive.navigation.road_facts import RoadLanes
  lanes = RoadLanes()
  assert lanes.known and set(np.unique(lanes.value)) <= set(range(2, 8))
  k = int(np.flatnonzero((lanes.road[lanes.line] == 0) & (lanes.value[lanes.line] == 3) & (lanes.left > 300))[0])
  a, b = lanes.a[k], lanes.b[k]
  d = (b - a) * [1, np.cos(np.radians(a[0]))]
  path = np.array([[0., 0.], d / np.hypot(*d) * 20.])
  assert lanes.count(*a, path, ('motorway', False)) == 3
  assert lanes.count(*a, path, ('residential', False)) is None and lanes.count(*a, None, ('motorway', False)) is None
  assert lanes.count(0., 0., path, ('motorway', False)) is None
  assert not RoadLanes('/nowhere.npz').known


def test_the_lanes_around_are_roads_with_their_direction():
  from openpilot.selfdrive.navigation.road_facts import METRES, RoadLanes
  lanes = RoadLanes()
  rows = lanes.around(25.0418, 121.549, 600.)
  assert lanes.known and len(rows) > 20
  for count, one_way, main, points in rows:
    assert 2 <= count <= 7 and type(one_way) is bool and type(main) is bool and len(points) >= 4 and len(points) % 2 == 0
    assert all(abs(lat - 25.0418) * METRES < 6000 for lat in points[::2])
  # A road for both directions is there once each way, the other way round
  both = [points for _, one_way, _, points in rows if not one_way]
  ends = {(*points[:2], *points[-2:]) for points in both}
  assert both and any((*points[-2:], *points[:2]) in ends for points in both)
  assert lanes.around(0., 0., 600.) == []
