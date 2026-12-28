import json
import sys
import time

import pytest

from openpilot.selfdrive.navd import offline_route as r

STEPS = [
  {'distance': 200., 'duration': 20., 'geometry': {'coordinates': [[121.5, 25.0], [121.501, 25.0], [121.502, 25.0]]},
   'bannerInstructions': [{'distanceAlongGeometry': 200., 'primary': {'type': 'turn', 'modifier': 'left', 'text': ''}}]},
  {'distance': 100., 'duration': 10., 'geometry': {'coordinates': [[121.502, 25.0], [121.502, 25.001]]},
   'bannerInstructions': [{'distanceAlongGeometry': 100., 'primary': {'type': 'arrive', 'modifier': 'right', 'text': '目的地'}}]}]


class Actor:
  def __init__(self, fail_limits=False):
    self.asked, self.fail_limits = [], fail_limits

  def route(self, text):
    self.asked.append(json.loads(text))
    return json.dumps({'routes': [{'distance': 300., 'legs': [{'steps': STEPS}]}]})

  def trace_attributes(self, text):
    self.asked.append(json.loads(text))
    if self.fail_limits:
      raise RuntimeError
    return json.dumps({'edges': [{'speed_limit': 50, 'begin_shape_index': 0, 'end_shape_index': 1},
                                 {'speed_limit': 255, 'begin_shape_index': 1, 'end_shape_index': 2}, {'begin_shape_index': 2, 'end_shape_index': 3}]})


def test_answer_has_what_navd_reads():
  actor = Actor()
  leg = r.compute(actor, [[121.5, 25.0], [121.502, 25.0], [121.502, 25.001]], 359.6, 'zh-CHT')['routes'][0]['legs'][0]
  assert leg['annotation']['maxspeed'] == [{'speed': 50, 'unit': 'km/h'}, {'unknown': True}, {'unknown': True}]
  assert [s['bannerInstructions'][0]['primary']['text'] for s in leg['steps']] == ['左轉', '目的地']
  route, trace = actor.asked
  assert [p['type'] for p in route['locations']] == ['break', 'through', 'break']  # one leg, also over intermediate places
  assert route['locations'][0]['heading'] == 0 and 'heading' not in route['locations'][1]
  assert len(trace['shape']) == 4  # the shared point between two steps counts once


def test_without_a_road_in_our_direction_any_direction_will_do():
  class OneWay(Actor):
    def route(self, text):
      if 'heading' in json.loads(text)['locations'][0]:
        raise RuntimeError('No suitable edges near location')
      return super().route(text)

  actor = OneWay()
  assert r.compute(actor, [[121.5, 25.0], [121.502, 25.001]], 90., 'zh')['routes']
  assert 'heading_tolerance' not in actor.asked[0]['locations'][0]


def test_a_sentence_in_place_of_a_road_name_becomes_a_short_turn():
  steps = [dict(STEPS[0], bannerInstructions=[{'distanceAlongGeometry': 200., 'primary': {'type': 'fork', 'modifier': 'straight', 'text': '在岔路口保持直行。'}}]),
           dict(STEPS[1], maneuver={'instruction': '在岔路口保持直行。'})]
  leg = r.complete({'routes': [{'legs': [{'steps': steps}]}]}, [], 'zh-CHT')['routes'][0]['legs'][0]
  assert [s['bannerInstructions'][0]['primary']['text'] for s in leg['steps']] == ['直行', '目的地']


def test_route_stands_without_speed_limits():
  leg = r.compute(Actor(fail_limits=True), [[121.5, 25.0], [121.502, 25.001]], None, 'en')['routes'][0]['legs'][0]
  assert leg['annotation']['maxspeed'] == [{'unknown': True}] * 3 and leg['steps'][0]['bannerInstructions'][0]['primary']['text'] == 'Turn left'


@pytest.mark.parametrize('primary,text', [({'type': 'off ramp', 'modifier': 'slight right'}, '駛出匝道'), ({'type': 'rotary', 'modifier': 'right'}, '進入圓環'),
                                          ({'type': 'continue', 'modifier': 'uturn'}, '迴轉'), ({}, '直行')])
def test_roads_without_a_name(primary, text):
  assert r.turn_text(primary, 'zh-CHT') == text


@pytest.fixture
def root(tmp_path):
  (tmp_path / 'lib/valhalla').mkdir(parents=True)
  (tmp_path / 'lib/valhalla/__init__.py').write_text('')
  (tmp_path / 'taiwan.tar').write_bytes(bytes(1_000_001))
  return tmp_path


def fake(root, body):
  return r.OfflineRouter(root, [sys.executable, '-u', '-c', 'import sys,json,time\nfor line in sys.stdin:\n  q=json.loads(line)\n  ' + body])


def test_needs_the_roads_and_the_engine(tmp_path, root):
  empty = tmp_path / 'empty'
  assert r.network(empty) is None and r.OfflineRouter(empty).route([[1, 2], [3, 4]], None, 'en') is None
  assert r.network(root).name == 'taiwan.tar'
  (root / 'lib/valhalla/__init__.py').unlink()
  assert r.network(root) is None


def test_process_is_kept_between_routes_and_ends_when_idle(root, monkeypatch):
  router = fake(root, "print(json.dumps({'routes': [q]}))")
  assert router.route([[1, 2], [3, 4]], 10, 'en')['routes'][0]['points'] == [[1., 2.], [3., 4.]]
  first = router.process
  assert router.route([[1, 2], [3, 4]], None, 'en') and router.process is first
  router.rest()
  assert router.process is first
  monkeypatch.setattr(r, 'IDLE', 0.)
  time.sleep(.01)
  router.rest()
  assert router.process is None and first.poll() is not None


@pytest.mark.parametrize('body', ["sys.exit(1)", "print('broken')", "time.sleep(9)", "print(json.dumps({'error': 'RuntimeError'}))"])
def test_faults_only_mean_that_there_is_no_offline_route(root, monkeypatch, body):
  monkeypatch.setattr(r, 'TIMEOUT', .6)
  router = fake(root, body)
  assert router.route([[1, 2], [3, 4]], None, 'en') is None
  router.close()
