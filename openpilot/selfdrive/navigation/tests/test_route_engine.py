from concurrent.futures import Future
import json
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navd import navd
from openpilot.selfdrive.navd.helpers import Coordinate, coordinate_from_param


@pytest.fixture
def engine(monkeypatch, tmp_path):
  values = {'NavDestination': json.dumps({'latitude': 37.01, 'longitude': 127.01})}
  params = NS(get=values.get, put=values.__setitem__, remove=lambda key: values.pop(key, None))
  temporary = {}
  memory = NS(get=temporary.get, remove=lambda key: temporary.pop(key, None))
  monkeypatch.setattr(navd, 'STATE_PATH', tmp_path / 'state.json')
  monkeypatch.setattr(navd, 'Params', lambda path=None: memory if path == '/dev/shm/params' else params)
  published = []
  sm = type('SM', (dict,), {})(carState=NS(vEgo=0.))
  sm.valid, sm.alive = {'carState': True}, {'carState': True}
  engine = navd.RouteEngine(sm, NS(send=lambda name, value: published.append((name, value))))
  engine.last_position = Coordinate(37., 127.)
  monkeypatch.setattr(engine.offline, 'available', lambda: True)
  engine.temporary_values = temporary
  yield engine, values, published
  engine.executor.shutdown(wait=True)


def response():
  return {'routes': [{'legs': [{'annotation': {'maxspeed': [{'speed': 50, 'unit': 'km/h'}]}, 'steps': [
    {'distance': 100., 'duration': 12., 'geometry': {'coordinates': [[127., 37.], [127.01, 37.01]]}},
  ]}]}]}


def pending(engine):
  engine.pending = Future()
  engine.pending_destination = Coordinate(37.01, 127.01)
  engine.pending_waypoints = ''
  engine.pending_plan = engine.plan_from_params()


def test_pending_network_never_blocks_or_emits_old_instructions(engine):
  engine, _, published = engine
  pending(engine)
  engine.poll_route()
  engine.send_instruction()
  assert not published[-1][1].valid
  engine.pending.set_result(response())
  engine.poll_route()
  assert engine.step_idx == 0
  assert engine.route_geometry[0][0].annotations['maxspeed'] == pytest.approx(50 / 3.6)


@pytest.mark.parametrize('change', ['destination', 'clear', 'waypoints'])
def test_late_result_is_discarded_after_user_changes(engine, change):
  engine, values, published = engine
  pending(engine)
  engine.pending.set_result(response())
  if change == 'destination':
    values['NavDestination'] = json.dumps({'latitude': 38., 'longitude': 128.})
  elif change == 'clear':
    values['NavDestination'] = ''
  else:
    values['NavDestinationWaypoints'] = '[[127,37]]'
  engine.poll_route()
  assert engine.route is None and engine.pending is None
  assert not published


@pytest.mark.parametrize('value', ['', 'bad json', '[]', '{"latitude":NaN,"longitude":127}'])
def test_invalid_saved_destination_is_cleared(value):
  assert coordinate_from_param('NavDestination', NS(get=lambda _: value)) == (None, None)


def test_destination_change_immediately_clears_old_route_during_request(engine):
  engine, values, published = engine
  pending(engine)
  engine.pending.set_result(response())
  engine.poll_route()
  pending(engine)  # an old reroute is still downloading
  values['NavDestination'] = json.dumps({'latitude': 38., 'longitude': 128.})
  engine.recompute_route()
  engine.send_instruction()
  assert engine.route is None and not published[-1][1].valid
  assert len(published[-2][1].navRouteNavd.coordinates) == 0


def test_temporary_destination_precedes_persistent_destination(engine):
  engine, _, _ = engine
  engine.temporary_values['NavDestinationTemporary'] = json.dumps({'latitude': 38., 'longitude': 128.})
  assert engine.destination_from_params()[0] == Coordinate(38., 128.)
  engine.params_memory.remove('NavDestinationTemporary')
  assert engine.destination_from_params()[0] == Coordinate(37.01, 127.01)


@pytest.mark.parametrize('change', ['replace', 'clear'])
def test_temporary_destination_rejects_late_route_response(engine, change):
  engine, values, published = engine
  values['NavDestination'] = ''
  engine.temporary_values['NavDestinationTemporary'] = json.dumps({'latitude': 37.01, 'longitude': 127.01})
  pending(engine)
  engine.pending.set_result(response())
  if change == 'replace':
    engine.temporary_values['NavDestinationTemporary'] = json.dumps({'latitude': 38., 'longitude': 128.})
  else:
    engine.params_memory.remove('NavDestinationTemporary')
  engine.poll_route()
  assert engine.route is None and not published


def test_arrival_ends_the_navigation(engine):
  engine, values, _ = engine
  engine.temporary_values['NavDestinationTemporary'] = values['NavDestination']
  pending(engine)
  engine.pending.set_result(response())
  engine.poll_route()
  engine.last_position = Coordinate(37.00999, 127.00999)
  engine.sm['carState'].vEgo = 5.
  engine.follow()
  engine.send_instruction()
  assert engine.route is not None               # still rolling
  engine.sm['carState'].vEgo = 0.
  engine.send_instruction()
  assert engine.route is None and not engine.temporary_values and engine.destination_from_params() == (None, None)
  assert engine.state == 'arrived'
  engine.recompute_route()
  assert engine.route is None and engine.pending is None


def test_guidance_goes_on_in_a_tunnel(engine, monkeypatch):
  engine, values, published = engine
  pending(engine)
  engine.pending.set_result(response())
  engine.poll_route()
  clock = [100.]
  monkeypatch.setattr(navd.time, 'monotonic', lambda: clock[0])
  engine.follow()
  engine.sm['carState'].vEgo = 20.
  clock[0] += 3.
  assert engine.coast() and engine.progress.along == pytest.approx(60., abs=.1)
  engine.send_instruction()
  assert published[-1][1].valid and published[-1][1].navInstruction.maneuverDistance == pytest.approx(40., abs=1)
  values['NavDestination'] = ''                 # ended by the driver meanwhile
  assert not engine.coast()
  engine.sm.valid['carState'] = False
  assert not engine.coast()


def test_leaving_the_route_asks_for_another_one(engine, monkeypatch):
  engine, _, _ = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or response())
  pending(engine)
  engine.pending.set_result(response())
  engine.poll_route()
  engine.recompute_route()
  assert engine.pending is None
  engine.last_position = Coordinate(37.002, 126.999)
  engine.last_bearing = None
  engine.sm['carState'].vEgo = 10.
  engine.follow()
  engine.recompute_route()
  assert engine.pending is None                                     # one position alone
  engine.follow()
  engine.recompute_route()
  assert engine.state == 'searching' and engine.route is not None  # the old guidance stays until the new one is there
  engine.pending.result(5)
  engine.poll_route()
  assert engine.state == 'ready' and len(asked) == 1 and asked[0][0][0] == (126.999, 37.002)


def drive(engine, monkeypatch, *, external=False, active=0, seconds=1):
  """Some updates of the running engine, as main() makes them."""
  engine.sm.update = lambda _: None
  engine.sm.updated = {'managerState': False}
  engine.sm.valid['carrotMan'] = engine.sm.alive['carrotMan'] = True
  engine.sm['carrotMan'] = NS(activeCarrot=active, externalNavigation=external)
  position = NS(latitude=engine.last_position.latitude, longitude=engine.last_position.longitude, course=None)
  monkeypatch.setattr(engine.position, 'update', lambda *a, **k: position)
  for _ in range(seconds):
    if engine.pending is not None:
      engine.pending.result(5)
    engine.update()


@pytest.mark.parametrize('active', [3, 4, 5, 6])
def test_zones_and_cameras_of_the_car_do_not_end_the_guidance(engine, monkeypatch, active):
  engine, _, published = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or response())
  ready(engine)
  route = engine.route
  for number in (active, 0, active, 0):
    drive(engine, monkeypatch, active=number, seconds=2)
    assert published[-1][0] == 'navInstruction' and published[-1][1].valid
  assert engine.route is route and not asked


def test_guidance_goes_on_after_another_app_without_a_new_route(engine, monkeypatch):
  engine, _, published = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or response())
  ready(engine)
  drive(engine, monkeypatch, external=True, seconds=3)
  assert engine.state == 'external' and not published[-1][1].valid
  drive(engine, monkeypatch)
  assert engine.state == 'ready' and published[-1][1].valid and not asked


def test_car_beside_the_road_does_not_ask_for_the_same_route_again_and_again(engine, monkeypatch):
  engine, _, _ = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or response())
  engine.last_position = Coordinate(37.0007, 126.9993)              # about 100 m from the first road
  for speed in (0., 2.):
    engine.sm['carState'].vEgo = speed
    drive(engine, monkeypatch, seconds=60)
  assert len(asked) == 1 and engine.state == 'ready'


def test_new_routes_come_with_growing_pauses_until_one_is_followed(engine, monkeypatch):
  engine, values, _ = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or None)
  ready(engine)
  choose(values, stops=[{'latitude': 1., 'longitude': 1., 'place_name': 'island'}])
  drive(engine, monkeypatch, seconds=60)
  assert 2 <= len(asked) <= 10 and engine.route is not None and engine.state == 'no_route'
  engine.recompute_backoff = 3
  engine.progress.along = navd.SETTLED + 1.
  engine.progress.update = lambda *a: None
  engine.follow()
  assert engine.recompute_backoff == 0


def test_direction_of_a_standing_car_is_not_used(engine, monkeypatch):
  engine, _, _ = engine
  clock = [100.]
  monkeypatch.setattr(navd.time, 'monotonic', lambda: clock[0])
  position = NS(latitude=37., longitude=127., course=80.)
  monkeypatch.setattr(engine.position, 'update', lambda *a, **k: position)
  engine.update_location()
  position.course, clock[0] = None, 110.
  engine.update_location()
  assert engine.last_bearing == 80.                                 # at a red light the car still stands this way
  clock[0] = 100. + navd.COURSE_AGE + 1.
  engine.update_location()
  assert engine.last_bearing is None


def test_reasons_for_no_route_are_told(engine, monkeypatch):
  engine, values, _ = engine
  monkeypatch.setattr(engine.offline, 'available', lambda: False)
  engine.recompute_route()
  assert json.loads(navd.STATE_PATH.read_text()) == {'state': 'no_data'}
  pending(engine)
  engine.pending.set_result(None)
  engine.poll_route()
  assert engine.state == 'no_route'
  values['NavDestination'] = ''
  engine.recompute_route()
  assert engine.state == 'idle'


@pytest.mark.parametrize('age,kept', [(60, True), (11 * 3600, True), (13 * 3600, False), (-3600, False), (None, True)])
def test_a_destination_survives_a_break_but_not_the_night(engine, age, kept):
  engine, values, _ = engine
  place = json.loads(values['NavDestination'])
  if age is not None:
    place['time'] = navd.time.time() - age
  values['NavDestination'] = json.dumps(place)
  engine.drop_old_destination()
  assert ('NavDestination' in values) == kept


def choose(values, **more):
  values['NavDestination'] = json.dumps({**json.loads(values['NavDestination']), **more})


def ready(engine):
  pending(engine)
  engine.pending.set_result(response())
  engine.poll_route()


def test_the_chosen_way_and_stops_are_asked_for(engine, monkeypatch):
  engine, values, _ = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or response())
  ready(engine)
  choose(values, route='free', stops=[{'latitude': 37.004, 'longitude': 127.004, 'place_name': 'x'}])
  engine.recompute_route()
  assert engine.route is not None and engine.state == 'searching'   # the old one is driven until the new one is there
  engine.pending.result(5)
  engine.poll_route()
  assert asked[0][0][1] == (127.004, 37.004) and asked[0][3:] == ('free', True) and engine.plan == ('free', ((127.004, 37.004),))
  engine.recompute_route()
  assert engine.pending is None and len(asked) == 1


def test_a_stop_is_done_after_it_was_reached(engine, monkeypatch):
  engine, values, _ = engine
  monkeypatch.setattr(engine.offline, 'route', lambda *a: response())
  stops = [{'latitude': 37.004, 'longitude': 127.004, 'place_name': 'x'}, {'latitude': 37.008, 'longitude': 127.008, 'place_name': 'y'}]
  choose(values, stops=stops)
  ready(engine)
  engine.pass_stops()
  assert len(json.loads(values['NavDestination'])['stops']) == 2
  engine.last_position = Coordinate(37.0041, 127.0041)
  engine.pass_stops()
  assert json.loads(values['NavDestination'])['stops'] == stops[1:] and engine.plan == ('fast', ((127.008, 37.008),))
  engine.recompute_route()
  assert engine.pending is None                                     # and the route stays as it is
  for lat in (37.007, 37.0079, 37.0110):                            # passed on the road beside it
    engine.last_position = Coordinate(lat, 127.0094)
    engine.pass_stops()
  assert json.loads(values['NavDestination'])['stops'] == []


@pytest.mark.parametrize('more', [{'route': 'fastest'}, {'stops': [{'latitude': 1}]}, {'stops': 5}, {'stops': [{'latitude': 1., 'longitude': 1.}] * 9}])
def test_a_damaged_choice_is_the_fastest_way(engine, more):
  engine, values, _ = engine
  choose(values, **more)
  assert engine.plan_from_params() == ('fast', ())


def test_a_new_destination_and_a_finished_route_do_not_wait_for_the_next_second(engine, monkeypatch):
  engine, values, published = engine
  asked = []
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or None)
  engine.gps_ok = True
  engine.tick()
  engine.pending.result(5)
  engine.tick()
  assert engine.state == 'no_route' and len(asked) == 1
  for _ in range(20):                                       # the same wish again is counted by update() alone
    engine.tick()
  assert len(asked) == 1 and engine.recompute_countdown == 1
  engine.recompute_countdown, engine.recompute_backoff = 64, 6
  monkeypatch.setattr(engine.offline, 'route', lambda *a: asked.append(a) or response())
  values['NavDestination'] = json.dumps({'latitude': 37.01, 'longitude': 127.01, 'route': 'free'})
  engine.tick()                                             # not after a minute because of the attempts before
  engine.pending.result(5)
  engine.tick()
  assert engine.state == 'ready' and len(asked) == 2 and asked[1][3] == 'free' and published[-1][1].valid
  values['NavDestination'] = ''
  engine.tick()
  assert engine.route is None and engine.state == 'idle' and not published[-1][1].valid


def test_the_router_stays_ready_on_the_way(engine, monkeypatch):
  engine, _, _ = engine
  rests = []
  monkeypatch.setattr(engine.offline, 'rest', lambda: rests.append(1))
  ready(engine)
  engine.poll_route()
  assert not rests
  engine.clear_route()
  engine.poll_route()
  assert rests
