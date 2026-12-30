import json
import os
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.ui.map_facts import FactReader, MapFacts, edges, far

EMPTY = {'limit': None, 'points': [], 'exit': None, 'bridge': None}


def told(speed=0., signal=None, seconds=2., **row):
  facts = MapFacts(NS(read=lambda now: {**EMPTY, **row, 'time': now}))
  for i in range(round(seconds * 20)):
    facts.update(i / 20, speed, signal)
  return facts


def test_one_hint_at_a_time():
  points, out = [[300., 'camera', 60], [80., 'zebra', 0]], [900., '圓山', '001']
  assert told(points=points, exit=out).hint == {'kind': 'camera', 'distance': 300., 'limit': 60}
  assert told(exit=out, bridge=[-50., 600., 1]).hint['name'] == '圓山'
  assert told(bridge=[-50., 600., 1]).hint == {'kind': 'elevated', 'distance': 600.}
  assert told(bridge=[-50., 600., 0], signal=150.).hint is None  # the light comes first
  assert told(points=points, signal=150.).hint is None and told(points=points, signal=400.).hint['kind'] == 'camera'
  assert told(exit=[2400., '圓山', '']).hint is None
  assert told(points=points).zebras == (80.,)


def test_walls_rise_before_the_bridge_and_go_down_after_it():
  row = {'now': [200., 500., 1]}
  facts = MapFacts(NS(read=lambda now: {**EMPTY, 'bridge': row['now'] and [row['now'][0] - 20 * now, row['now'][1] - 20 * now, 1], 'time': now}))
  heights = []
  for i in range(600):
    if i / 20 * 20 > 500:
      row['now'] = None
    facts.update(i / 20, 20., None)
    heights.append(facts.bridge[2] if facts.bridge else 0.)
  assert heights[9 * 20 - 5] == 0 and heights[11 * 20] == 1 and heights[24 * 20] == 1 and heights[27 * 20] == 0
  assert max(abs(a - b) for a, b in zip(heights, heights[1:], strict=False)) < .1


def test_the_distance_runs_evenly_over_jumps_of_the_map():
  facts = MapFacts(NS(read=lambda now: {**EMPTY, 'exit': [1000 - 25 * int(now) + (8 if int(now) % 2 else 0), 'A', ''], 'time': int(now)}))
  seen = []
  for i in range(400):
    facts.update(i / 20, 25., None)
    seen.append(facts.hint['distance'])
  steps = [a - b for a, b in zip(seen, seen[1:], strict=False)]
  assert min(steps) > 0 and max(steps) < 3


def test_old_or_broken_rows_tell_nothing(tmp_path):
  path = tmp_path / 'f.json'
  facts = MapFacts(FactReader(path))
  facts.update(1., 10.)
  assert facts.hint is None and facts.limit is None
  path.write_text(json.dumps({**EMPTY, 'time': 2., 'limit': 100}))
  facts.update(2., 10.)
  assert facts.limit == 100
  facts.update(5.5, 10.)
  assert facts.limit is None
  for i, text in enumerate(('[]', '{"time": 6}', '{"time": 6, "limit": null, "points": [1], "exit": null, "bridge": null}')):
    path.write_text(text)
    os.utime(path, ns=(i + 1, i + 1))
    facts.update(6. + i, float('nan'))
    assert facts.hint is None and facts.zebras == () and facts.bridge is None
  assert json.dumps(facts.shared())


def test_edges_only_where_the_camera_sees_them():
  line = lambda y: NS(x=[0., 100.], y=[y, y])  # noqa: E731
  model = NS(position=line(.5), roadEdges=[line(-5.), line(9.)], roadEdgeStds=[.2, 3.])
  assert edges(model) == [pytest.approx(-5.5), None]


@pytest.mark.parametrize('metres,metric,text', [(1240., True, '1.2 km'), (976., True, '1.0 km'), (683., True, '700 m'), (184., True, '180 m'), (3., True, '10 m'),
                                               (1600., False, '1.0 mi'), (100., False, '350 ft')])
def test_far(metres, metric, text):
  assert far(metres, metric) == text
