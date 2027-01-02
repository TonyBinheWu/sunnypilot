import json
import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.navigation import road_manners as rm
from openpilot.selfdrive.navigation.auto_lane_change import queue

PLACE = (40., 58.)   # a junction, m from where we begin


def approach(lead, speed=10., places=(PLACE,), lights=(36.,), gas=lambda t: False, seconds=40.):
  """Drives behind a lead: lead(t) -> (place, speed). The planner is a simple one that keeps 5 m to it and obeys the cap.
  Returns (junctions, where we are at the end, hardest braking, whether we stood on the junction)."""
  junctions, x, v, hardest, stood = rm.Junctions(), 0., speed, 0., False
  for i in range(round(seconds * 10)):
    t = i * .1
    at, goes = lead(t)
    cap = junctions.update(100. + t, v, x, list(places), list(lights), (at - x, goes), gas(t))
    wish = min(speed, goes + math.sqrt(3. * max(0., at - x - 5.)))
    if cap is not None:
      wish = min(wish, cap)
    a = max(-3. if cap is None else -2., min(1.2, (wish - v) * 1.5))  # as upstream_planner.EASING
    v = max(0., v + a * .1)
    x += v * .1
    hardest = min(hardest, a)
    stood |= v < .5 and places[0][0] < x < places[0][1] + 4.7 if places else False
  return junctions, x, hardest, stood


def queue_beyond(t):
  return 62., 0.       # its rear 4 m behind the junction: no room for us


def test_it_waits_before_the_junction_and_not_on_it():
  junctions, x, hardest, stood = approach(queue_beyond)
  assert junctions.at and not stood and 30. < x < PLACE[0] - 3. and hardest >= -2.
  # Without it we would stand there
  assert approach(queue_beyond, lights=())[3]


def test_it_goes_on_when_there_is_room_again():
  junctions, x, _, stood = approach(lambda t: (62., 0.) if t < 15. else (62. + 6. * (t - 15.), 6.))
  assert junctions.at is None and not stood and x > PLACE[1] + 20.


def one(speed, driven, lead, places=(PLACE,), lights=(36.,), seconds=2.):
  junctions = rm.Junctions()
  for i in range(round(seconds * 10) + 1):
    cap = junctions.update(i * .1, speed, driven, list(places), list(lights), lead, False)
  return cap


def test_it_does_not_wait_without_a_reason():
  for lead in (lambda t: (75., 0.), lambda t: (62. + 8. * t, 8.)):  # room behind him, or he drives
    assert approach(lead)[0].at is None and approach(lead)[1] > PLACE[0]
  for places, lights in (((), (36.,)), ((PLACE,), ()), ((PLACE,), (100.,))):  # an alley or no junction at all
    assert one(8., 10., (52., 0.), list(places), list(lights)) is None
  # Too late to stop gently, or already on it
  assert one(12., 30., (32., 0.)) is None and one(2., 41., (21., 0.)) is None
  # He has only just stopped, or he starts at the green light
  assert one(3., 22., (40., 0.)) is not None and one(3., 22., (40., 0.), seconds=1.) is None and one(0., 20., (42., 1.5)) is None
  assert one(7., 10., (52., 0.), seconds=.4) is not None


def test_the_gas_pedal_goes_on_and_it_stays_so():
  junctions, x, _, _ = approach(queue_beyond, gas=lambda t: 10. < t < 11.)
  assert junctions.at is None and x > PLACE[0]


def tunnel(length, lat=24.9, more=0., width=5.):
  row = np.array([[-50., 0., -50. + length, 0., width, 0, more]])
  return NS(lat=lat, lon=121.7, tunnels=row)


def test_a_long_tunnel_is_known_before_its_mouth_and_while_there_is_no_fix():
  here = {'lat': 24.9, 'lon': 121.7, 'heading': 0.}
  assert rm.long_tunnel(tunnel(3000.), **here) and not rm.long_tunnel(tunnel(600.), **here) and rm.long_tunnel(tunnel(700., more=2.), **here)
  before = {**here, 'lat': 24.9 - 250 / 111319.49}
  assert rm.long_tunnel(tunnel(3000.), **before) and not rm.long_tunnel(tunnel(3000.), **{**here, 'lat': 24.9 - 500 / 111319.49})
  assert not rm.long_tunnel(tunnel(3000.), **{**here, 'heading': math.pi / 2}) and not rm.long_tunnel(None, **here)
  t = rm.Tunnels()
  assert t.update(0., True, 0.) and t.update(100., None, 2000.) and t.update(400., None, 9000.)
  assert t.update(401., False, 9020.) and not t.update(405., False, 9100.)
  assert rm.Tunnels().update(0., None, 0.) is False
  t.update(500., True, 9500.)
  assert not t.update(900., None, 9500. + rm.FARTHEST + 1)


def bikes(objects, speed, seconds=1., gas=False):
  b = rm.Bikes()
  for i in range(round(seconds * 10) + 1):
    found = b.update(i * .1, speed, objects, gas)
  return found


def test_motorcycles_go_first():
  front, beside, far = [('motorcycle', 2., .4)], [('motorcycle', 1., 2.2)], [('motorcycle', 20., .5)]
  assert bikes(front, 0.) == (rm.STAND, rm.BIKE_TIME) and bikes(beside, 0.) == (rm.GENTLE, 0.) and bikes(beside, 9.) == (None, 0.)
  assert bikes(far, 10.) == (None, rm.BIKE_TIME) and bikes(far, 20.) == (None, 0.) and bikes([('car', 2., .4)], 0.) == (None, 0.)
  assert bikes(front, 0., gas=True)[0] is None and bikes(front, 0., seconds=.1)[0] is None
  b = rm.Bikes()
  for i in range(10):
    b.update(i * .1, 0., front, False)
  assert b.update(1.2, 0., [], False)[0] == rm.STAND and b.update(2.2, 0., [], False)[0] is None


def test_the_queue_of_the_exit():
  place = lambda d: (1.8, 5.2)  # noqa: E731
  row = [(40., 3.5, 5.), (52., 3.5, 4.), (64., 3.4, 4.)]
  assert queue(place, row, 25.) and not queue(place, row[:1], 25.) and not queue(place, [(d, -3.5, v) for d, _, v in row], 25.)
  assert not queue(place, [(d, y, 22.) for d, y, _ in row], 25.) and not queue(place, [(40., 3.5, 5.), (42., 3.5, 5.)], 25.)


def test_switches_and_what_is_told(tmp_path):
  told, on = [], {}
  manners = rm.Manners(NS(get_bool=lambda k: on.get(k, False)), told.append)
  car = NS(canValid=True, gearShifter='drive', vEgo=0., gasPressed=False)
  args = {'car': car, 'lead': (52., 0.), 'places': [PLACE], 'lights': [36.], 'driven': 10., 'objects': [('motorcycle', 2., .4)], 'found_tunnel': True, 'queue': True}
  assert manners.read(0.) is False
  manners.update(0., **args)
  assert not told and not manners.tunnel
  on |= dict.fromkeys(rm.PARAMS, True)
  assert manners.read(2.)
  for i in range(20):
    value = manners.update(2. + i * .1, **args)
  assert value['why'] == 'motorcycles' and value['least'] == rm.TUNNEL_TIME and manners.tunnel
  on.clear()
  manners.read(4.)
  manners.update(4., **args)
  count = len(told)
  assert told[-1]['cap'] is None and told[-1]['least'] == 0.  # once more that it is over
  manners.update(4.1, **args)
  assert len(told) == count


def test_the_planner_reads_it_gently_and_not_when_it_is_old(tmp_path):
  path = tmp_path / 'm.json'
  reader = rm.Reader(.05, path)
  assert reader.update(0., 1.45) == 1.45 and reader.cap is None
  rm.write({'time': 10., 'cap': 4.2, 'why': 'motorcycles', 'least': 2.2, 'more': 0.}, path)
  first = reader.update(10.1, 1.45)
  assert 1.45 < first < 1.46 and reader.cap == 4.2 and reader.why == 'motorcycles'
  for _ in range(200):
    last = reader.update(10.5, 1.45)
  assert last == pytest.approx(2.2) and reader.update(11.5, 1.45) < 2.2 and reader.cap is None
  for text in ('{', '[]', json.dumps({'time': 20., 'cap': 'x', 'why': '', 'least': 0., 'more': 0.}), json.dumps({'time': 20., 'cap': 500., 'why': '', 'least': 99., 'more': 9.})):
    path.write_text(text)
    assert reader.update(20.1, 1.45) < 2.3 and reader.cap is None


def test_the_real_planner_stops_before_the_junction_stands_and_starts_again(monkeypatch):
  from openpilot.selfdrive.controls.lib import upstream_planner as module
  from openpilot.selfdrive.controls.tests.test_sunny_planner import inputs
  monkeypatch.setattr(module, 'Params', lambda: NS(get_bool=lambda _: False))
  planner = module.LongitudinalPlanner(NS(openpilotLongitudinalControl=True, longitudinalActuatorDelay=.2), init_v=9., sunny=True)
  sm, junctions, x, v, stood, hardest, why = inputs(), rm.Junctions(), 0., 9., None, 0., set()
  model, lead = sm['modelV2'], sm['radarState'].leadOne
  model.action.desiredAcceleration, model.action.shouldStop, model.orientationRate.z, model.velocity.x = 1., False, [0.], [9.]
  sm.valid = dict.fromkeys(sm, True)
  for i in range(round(45 / .05)):
    t = i * .05
    at, goes = queue_beyond(t) if t < 25. else (62. + 7. * (t - 25.), 7.)
    sm.logMonoTime = dict.fromkeys(sm, 10_000_000_000 + i * 50_000_000)
    sm['radarState'].mdMonoTime = sm.logMonoTime['modelV2']
    sm['carState'].vEgo, sm['carState'].vCruise, sm['carState'].standstill = v, 50., v < .01
    lead.status, lead.radar, lead.dRel, lead.vLead, lead.vLeadK, lead.vRel, lead.aLeadTau = True, True, at - x, goes, goes, goes - v, 1.5
    cap = junctions.update(t, v, x, [PLACE], [36.], (at - x, goes), False)
    planner.manners = NS(cap=cap, why='junctionClear', update=lambda now, follow: follow)
    planner.update(sm)
    a = -1.5 if planner.output_should_stop and v < .4 else float(planner.output_a_target)
    v = max(0., v + a * .05)
    x += v * .05
    hardest = min(hardest, a)
    if 20. < t < 24.9:
      stood = x if stood is None else stood
      assert v == 0. and planner.output_should_stop and x == stood
      why.add(planner.speed_reason)
  assert 29. < stood < PLACE[0] - 4. and hardest > -2.6 and why == {'junctionClear'}
  assert x > PLACE[1] + 10. and v > 4.
