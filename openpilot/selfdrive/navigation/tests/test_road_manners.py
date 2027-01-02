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
  args = {'car': car, 'lead': (52., 0.), 'places': [PLACE], 'lights': [36.], 'driven': 10., 'objects': [('motorcycle', 2., .4)], 'found_tunnel': True, 'queue': True, 'rows': heads('red')}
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


def test_never_on_a_level_crossing():
  rail = [46.]
  def drive(lead, seconds=30., gas=False):
    junctions, x, v = rm.Junctions(), 0., 9.
    for i in range(round(seconds * 10)):
      at, goes = lead(i * .1)
      cap = junctions.update(i * .1, v, x, [], [], (at - x, goes), gas, rail)
      wish = min(9., goes + math.sqrt(3. * max(0., at - x - 5.)), 99. if cap is None else cap)
      v = max(0., v + max(-3. if cap is None else -2., min(1.2, (wish - v) * 1.5)) * .1)
      x += v * .1
    return junctions, x, v
  junctions, x, v = drive(lambda t: (58., 0.))  # he stands 6 m behind the tracks
  assert junctions.at and v < .01 and x < 46. - rm.TRACKS - 3.
  junctions, x, v = drive(lambda t: (52. + .6 * t, .6), seconds=12.)  # he crawls over them, we wait on this side
  assert junctions.at and x < 46. - rm.TRACKS - 3.
  assert drive(lambda t: (58., 0.), gas=True)[1] > 46. and drive(lambda t: (58. + 6. * t, 6.))[1] > 60.


def heads(*colors, aside=2., near=60.):
  return [(near, aside, 5., True, color, .5) for color in colors]


def test_which_lamp_counts():
  assert rm.lamp(heads('red'), 50.) == 'red' and rm.lamp(heads('red', 'red', 'unknown'), 50.) == 'red' and rm.lamp([], 50.) is None
  # A green arrow beside red: which way it points is not known
  assert rm.lamp(heads('red', 'green'), 50.) is None
  # For another road
  assert rm.lamp(heads('red', aside=20.), 50.) is None and rm.lamp(heads('red', near=5.), 90.) is None
  assert rm.lamp([('bearing', .1, .2, True, 'yellow', .5, 1.4)], 50.) == 'yellow' and rm.lamp([('bearing', .6, .2, True, 'red', .5, 1.4)], 50.) is None
  assert rm.lamp([('image', .55, .2, True, 'red', .5, None)], 50.) == 'red'


def crossing(colors, speed=12., seconds=40., line=True, gas=lambda t: False, lights=(50.,)):
  """colors(t, m to the light). Returns (signals, where at the end, speed, hardest braking, names told)."""
  signals, x, v, hardest, names, last = rm.Signals(), 0., speed, 0., set(), 0.
  for i in range(round(seconds * 10)):
    t = i * .1
    cap, why = signals.update(t, v, x, [PLACE] if line else [], list(lights), heads(*colors(t, 50. - x), near=max(3., 60. - x)), gas(t))
    names.add(why)
    limit = {'signalHold': 3.5, 'signalPrepare': 3.5}.get(why, 0.)
    a = 1.2 * min(1., speed - v) if cap is None or cap >= speed else max(-limit, min(1., (cap - v) * 1.5))
    a = max(a, last - .4)  # the jerk of the planner
    last = a
    v, x, hardest = max(0., v + a * .1), x + v * .1, min(hardest, a)
  return signals, x, v, hardest, names - {''}


def test_red_stops_before_the_line_and_green_goes_on():
  _, x, v, hardest, names = crossing(lambda t, d: ('red',), speed=11.)
  assert v < .01 and 31. < x < PLACE[0] - 4. and hardest >= -3.5 and names == {'signalHold'}
  _, x, v, *_ = crossing(lambda t, d: ('red',) if t < 15. else ('green',), speed=11.)
  assert x > 100. and v > 10.
  # Without the junction of the map the line is guessed from the light, without a light of the map nothing happens
  assert 30. < crossing(lambda t, d: ('red',), speed=11., line=False)[1] < 38. and crossing(lambda t, d: ('red',), lights=())[1] > 400.


def test_yellow_gets_ready_to_stop_or_goes_on_without_hurry():
  slow = crossing(lambda t, d: ('yellow',) if t < 3. else ('red',), speed=10.)
  assert slow[2] < .01 and slow[1] < PLACE[0] - 4. and slow[4] == {'signalPrepare', 'signalHold'} and slow[3] >= -3.5
  # 50 km/h and 20 m left: over the line in 1.5 s
  def late(t, d):
    return ('green',) if d > 36. else ('yellow',) if d > 2. else ()
  _, x, v, hardest, names = crossing(late, speed=13.9)
  assert x > 300. and hardest > -.5 and names == {'signalPrepare'}
  signals = rm.Signals()
  for i in range(6):
    told = signals.update(i * .1, 13.9, 14. + 1.39 * i, [PLACE], [50.], heads('yellow'), False)
  assert told == (13.9, 'signalPrepare')  # no faster than it was


def test_flashing_yellow_is_slow_and_careful():
  signals, x, v, _, names = crossing(lambda t, d: ('yellow',) if t % 1. < .5 else (), speed=8., seconds=60.)
  assert x > PLACE[1] + 20. and names == {'signalPrepare'}


def test_unclear_lamps_and_the_gas_pedal():
  assert crossing(lambda t, d: ('red', 'green'))[1] > 400. and crossing(lambda t, d: ('unknown',))[1] > 400.
  assert crossing(lambda t, d: ('red',) if t % 2. < .15 else ())[1] > 400.  # single pictures
  assert crossing(lambda t, d: ('red',), speed=11., gas=lambda t: 20. < t < 21.)[1] > 100.
  # We stand, the lamp is above the picture: after some seconds the model goes on alone
  _, x, *_ = crossing(lambda t, d: ('red',) if d > 16. else (), speed=11.)
  assert x > 100.


@pytest.mark.parametrize('kph', [25, 30, 40, 50, 60, 70])
def test_the_real_planner_never_passes_the_line_at_red_because_of_yellow(monkeypatch, kph):
  from openpilot.selfdrive.controls.lib import upstream_planner as module
  from openpilot.selfdrive.controls.tests.test_sunny_planner import inputs
  monkeypatch.setattr(module, 'Params', lambda: NS(get_bool=lambda _: False))
  lasts = 3. if kph <= 50 else 4.
  for line in range(5, 100, 5):
    planner = module.LongitudinalPlanner(NS(openpilotLongitudinalControl=True, longitudinalActuatorDelay=.2), init_v=kph / 3.6, sunny=True)
    sm, signals, x, v, edge, passed = inputs(), rm.Signals(), 0., kph / 3.6, line + rm.STOP_LINE, None
    model = sm['modelV2']
    model.action.desiredAcceleration, model.action.shouldStop, model.orientationRate.z, model.velocity.x = .8, False, [0.], [v]
    sm.valid = dict.fromkeys(sm, True)
    for i in range(round(25 / .05)):
      t = i * .05
      sm.logMonoTime = dict.fromkeys(sm, 10_000_000_000 + i * 50_000_000)
      sm['radarState'].mdMonoTime = sm.logMonoTime['modelV2']
      sm['carState'].vEgo, sm['carState'].vCruise, sm['carState'].standstill = v, float(kph), v < .01
      cap, why = signals.update(t, v, x, [(edge, edge + 18.)], [edge + 10.], heads('yellow' if t < lasts else 'red', near=max(3., edge + 20. - x)), False)
      planner.manners = NS(cap=cap, why=why, update=lambda now, follow: follow)
      planner.update(sm)
      a = -1.5 if planner.output_should_stop and v < .4 else float(planner.output_a_target)
      assert a >= -3.51
      v = max(0., v + a * .05)
      x += v * .05
      passed = t if passed is None and x > line else passed
    if v > .5:
      assert passed < lasts + .2, (kph, line)      # went on, and was over the line while it was yellow
    else:
      assert line - 4. < x < line + 3.5, (kph, line)  # or stands, in the worst case on the first metres after the line

