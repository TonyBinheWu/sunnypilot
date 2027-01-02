from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navigation import auto_lane_change as module
from openpilot.selfdrive.navigation.auto_lane_change import AutoLaneChange, attentive, dashed, ramp_side, route_side
from openpilot.selfdrive.navigation.lane_belief import LaneBelief, Road as Way
from openpilot.selfdrive.ui.tests.test_lane_suggestion import Road, lead

ON = {'AutoLaneChange': 1, 'LaneLineCheck': 3, 'LaneChangeRearGuard': 1}
ROUTE = {'NavLaneChange': 1, 'LaneLineCheck': 3, 'LaneChangeRearGuard': 1}


def run(seconds, values=ON, road=None, rear=True, way=('motorway', False, 3), chance=(.02, .96, .02), told=None, maneuver=None,
        radar=True, calm=False, queued=None, **more):
  """chance: of the lanes, None: as it is found out. told: what it asked for, maneuver: (m now, kind, modifier) ahead."""
  road = road or Road(**more)
  if radar and not road.others:
    road.others = [(100., 14., 15.)]  # far from our lanes, but it shows that the radar sees
  for key, value in {'steeringPressed': False, 'brakePressed': False, 'gasPressed': False}.items():
    if not hasattr(road['carState'], key):
      setattr(road['carState'], key, value)
  road.setdefault('selfdriveState', NS(alertSize='none'))
  road.setdefault('driverMonitoringState', NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                              visionPolicyState=NS(faceDetected=True, isDistracted=False)))
  road.valid = road.seen = dict.fromkeys((*road, 'liveTracks'), True)
  sent = []
  params = NS(get_bool=lambda k: bool(values.get(k)), get_int=lambda k: int(values.get(k, 0)), get=lambda k: None)
  changer = AutoLaneChange(params, sent.append, lambda: road.now)
  changer.rear = rear
  changer.calm, changer.joins_queue = calm, queued is not None
  if chance is not None:
    changer.belief = NS(reset=lambda: None, update=lambda now, way, model: None if way is None else list(chance))
  start = road.now

  def step(sm, now, **_):
    if maneuver is not None:
      sm.alive, sm.recv_time = sm.valid, dict.fromkeys(sm.valid, now)
      sm.valid = {**sm.valid, 'navInstructionCarrot': True}
      sm['navInstructionCarrot'] = NS(allManeuvers=[], maneuverDistance=maneuver[0] - (now - start) * sm['carState'].vEgo,
                                      maneuverType=maneuver[1], maneuverModifier=maneuver[2])
    if changer.update(sm, now, None if way is None else Way(now, *way)) is not None and told is not None:
      told.append(changer.why)
    if changer.queued:
      queued.append(now - start)
  if maneuver is not None:
    road.alive = road.recv_time = road.valid
  road.drive(seconds, NS(reset=lambda: None, update=step))
  return sent


def test_it_asks_once_behind_a_slow_vehicle_with_room_beside():
  sent = run(30)
  assert len(sent) == 1 and sent[0]['side'] == 'left' and sent[0]['auto'] is True
  assert sent[0]['stamp'] > 103.9  # three seconds behind it, one more until the place is sure


def test_a_lane_is_not_empty_because_nobody_looks():
  assert run(30) and not run(30, radar=False)
  inner = {'chance': (.95, .04, .01), 'radarState__leadOne': lead()}
  assert run(4, **inner) and not run(4, radar=False, **inner)


def test_nobody_is_passed_in_a_long_tunnel():
  assert run(30) and not run(30, calm=True)


def test_the_queue_of_the_exit_is_joined_at_its_end():
  # We are in the outer lane, the lane of the exit has begun beside us. Its queue stands further ahead
  far = {'way': ('motorway', False, 3, 900.), 'chance': (.0, .02, .98), 'maneuver': (900., 'off ramp', 'slight right')}
  def road(first, speed):
    r = Road(radarState__leadOne=lead())
    r.others = [(first, 3.5, speed), (first + 9., 3.5, speed), (first + 18., 3.5, speed)]
    return r
  told, queued = [], []
  assert [s['side'] for s in run(3, values=ROUTE, road=road(85., 9.), told=told, queued=queued, **far)] == ['right'] and told == ['queue']
  queued = []
  assert not run(3, values=ROUTE, road=road(30., 3.), queued=queued, **far) and queued  # no room there, but it is seen
  # Without its switch, without a queue, and too early
  assert not run(3, values=ROUTE, road=road(85., 9.), **far) and not run(3, values=ROUTE, road=road(85., 24.), queued=[], **far)
  assert not run(3, values=ROUTE, road=road(85., 9.), queued=[], **{**far,
         'maneuver': (2500., 'off ramp', 'slight right'), 'way': ('motorway', False, 3, 2500.)})


def test_it_passes_on_motorways_only():
  for way in (('trunk', False, 2), ('motorway', True, 2), ('motorway', False, None), None):
    assert not run(12, way=way, chance=None if way is None or way[2] is None else (.02, .98))


def test_from_any_lane_on_the_side_that_is_free():
  told, right = [], {'carState__leftLaneLine': 11}  # only the right is free
  # Three lanes, we are in the middle: the outer one only when it surely is no lane of an entry or an exit
  assert not run(12, **right)
  assert [row['side'] for row in run(45, told=told, **right)] == ['right'] and told == ['pass']
  assert not run(45, way=('motorway', False, 3, 1200.), **right) and run(45, way=('motorway', False, 3, 5000.), **right)
  # Four lanes, the lane on the right is not the outer one
  assert run(12, way=('motorway', False, 4, 800.), chance=(.02, .96, .01, .01), **right)[0]['side'] == 'right'
  assert not run(12, way=('motorway', False, 4, 800.), chance=(.0, .5, .5, .0), **right)
  # From the outer lane over the one beside it, with both free on the left
  assert run(12, chance=(.01, .01, .98))[0]['side'] == 'left' and run(12)[0]['side'] == 'left'


def test_the_inner_lane_is_left_again():
  inner, free = (.95, .04, .01), {'radarState__leadOne': lead()}
  told = []
  sent = run(4, chance=inner, told=told, **free)
  assert [row['side'] for row in sent] == ['right'] and told == ['inner']
  assert not run(6, chance=(.6, .3, .1), **free) and not run(6, chance=inner, carState__rightLaneLine=11, **free)
  assert not run(6, {**ON, 'AutoLaneChange': 0}, chance=inner, **free)
  # Somebody is beside, somebody slower is reached in 6 s, then one as fast as we are
  for others, count in (([(-3., 3.4, 26.)], 0), ([(50., 3.4, 18.)], 0), ([(50., 3.4, 26.)], 1)):
    assert len(run(4, chance=inner, road=Road(others, **free))) == count, others


def test_the_inner_lane_is_given_to_somebody_faster():
  def go(d, v, y=0., seconds=6, others=((40., 3.4, 22.),), motion='moving', **more):
    road, told = Road(list(others), **{'radarState__leadOne': lead(), **more}), []
    road.behind = [NS(measured=True, motion=motion, dRel=d, yRel=-y, vRel=v, trackId=1)]
    return [row['side'] for row in run(seconds, road=road, told=told, chance=more.pop('chance', (.95, .04, .01)))], told
  # The one on the right is slower, so that we would stay. He comes with 15 km/h more and is there in 7 s
  assert go(-36., 4.2) == (['right'], ['yield'])
  assert go(-80., 4.2)[1] == [] and go(-36., 1.)[1] == [] and go(-36., 4.2, y=3.4)[1] == [] and go(-36., 4.2, motion='oncoming')[1] == []
  # Close behind for some time, and one who falls back
  assert go(-22., 0., seconds=7)[1] == ['yield'] and go(-22., 0., seconds=3)[1] == [] and go(-22., -2., seconds=7)[1] == []
  # Somebody beside us, a solid line: then he has to wait
  assert go(-36., 4.2, others=[(-3., 3.4, 26.)])[1] == [] and go(-36., 4.2, carState__rightLaneLine=11)[1] == []


@pytest.mark.parametrize('distance,chance,more,side', [
  (1400., (.9, .05, .05), {}, 'right'), (1400., (.02, .96, .02), {}, 'right'), (1400., (.0, .1, .9), {}, None),
  (4900., (.9, .05, .05), {}, 'right'), (5200., (.9, .05, .05), {}, None), (3900., (.02, .96, .02), {}, 'right'), (4100., (.02, .96, .02), {}, None),
  (200., (.9, .05, .05), {}, None),
  (1400., (.02, .96, .02), {'exit': 700.}, None), (1400., (.98, .01, .01), {'exit': 700.}, 'right'),  # the outer lane leaves at another exit
  (1400., (.02, .96, .02), {'exit': 1350.}, 'right'),
])
def test_in_time_for_the_exit(distance, chance, more, side):
  assert route_side(Way(0., 'motorway', False, 3, **more), chance, (distance, 'off ramp', 'right'), 1) == side


def test_earlier_or_later_by_style_and_road():
  motorway, town = Way(0., 'motorway', False, 3), Way(0., 'primary', False, 3)
  middle = (.0, 1., .0)
  first = [max(d for d in range(100, 8000, 50) if route_side(motorway, middle, (float(d), 'off ramp', 'slight right'), style)) for style in (3, 2, 1, 0, None)]
  assert first == [6000, 5000, 4000, 3000, 4000]
  assert route_side(town, middle, (390., 'turn', 'left'), 1) == 'left' and route_side(town, middle, (390., 'turn', 'right'), 1) == 'right'
  assert route_side(town, middle, (450., 'turn', 'left'), 1) is None and route_side(town, (1., .0, .0), (300., 'turn', 'left'), 1) is None
  # Another junction first: its outer lane may only turn off
  lights = town._replace(signals=(120., 395.))
  assert route_side(lights, middle, (390., 'turn', 'left'), 1) is None and route_side(lights, middle, (190., 'turn', 'left'), 1) == 'left'
  assert route_side(motorway, middle, (2100., 'fork', 'slight left'), 1) is None and route_side(motorway, middle, (1900., 'fork', 'slight left'), 1) == 'left'
  for other in ((300., 'continue', 'straight'), (300., 'roundabout', 'right'), (300., 'turn', 'uturn'), None):
    assert route_side(town, middle, other, 1) is None


def test_the_way_up_to_a_motorway():
  town = Way(0., 'primary', False, 3)
  ramp = lambda d: (d, 'on ramp', 'slight right')  # noqa: E731
  assert route_side(town, (1., .0, .0), ramp(1690.), 1) == 'right' and route_side(town, (.0, 1., .0), ramp(1690.), 1) is None
  assert route_side(town, (.0, 1., .0), ramp(1490.), 1) == 'right'
  assert route_side(town, (.0, 1., .0), ramp(100.), 1) == 'right' and route_side(town, (.0, 1., .0), ramp(70.), 1) is None
  # A junction before it: only as far as beside the outer lane
  lights = town._replace(signals=(150.,))
  assert route_side(lights, (1., .0, .0), ramp(390.), 1) == 'right' and route_side(lights, (.0, 1., .0), ramp(390.), 1) is None


@pytest.mark.parametrize('lines,lanes,distance,side', [
  ((11, 10), (False, True), 400., 'right'), ((10, 11), (False, True), 400., None), ((10, 11), (True, False), 400., 'left'),
  ((11, 10), (False, True), 700., None), ((11, 10), (False, True), 60., None), ((11, 10), (True, True), 400., None), ((11, 10), (), 400., None),
  ((10, 10), (False, True), 400., None), ((10, 10), (False, False, True), 400., 'right'), ((11, 11), (False, True), 400., None),
  ((0, 10), (False, True), 400., None), ((11, 10), (False, False, True), 400., 'right'),
])
def test_the_two_directions_of_a_motorway(lines, lanes, distance, side):
  assert ramp_side(NS(leftLaneLine=lines[0], rightLaneLine=lines[1]), lanes, (distance, 'fork', 'slight right')) == side


def test_driver_monitoring_that_is_switched_off_holds_nothing_back():
  def may(**more):
    state = {'dm2Disabled': False, 'lockout': False, 'alertLevel': 'none', 'visionPolicyState': NS(faceDetected=True, isDistracted=False), **more}
    sm = type('SM', (dict,), {})(driverMonitoringState=NS(**state))
    sm.valid = sm.alive = sm.seen = {'driverMonitoringState': True}
    sm.recv_time, sm.logMonoTime = {'driverMonitoringState': 10.}, {'driverMonitoringState': int(10e9)}
    return attentive(sm, 10.1)
  unseen = NS(faceDetected=False, isDistracted=False)
  assert may() and may(dm2Disabled=True, visionPolicyState=unseen)
  assert not may(alertLevel='one') and not may(lockout=True) and not may(visionPolicyState=NS(faceDetected=True, isDistracted=True))


def test_the_route_needs_its_own_switch_and_stops_passing():
  exit_ahead, free = (1480., 'off ramp', 'right'), {'radarState__leadOne': lead()}
  told = []
  assert [row['side'] for row in run(4, ROUTE, maneuver=exit_ahead, told=told, **free)] == ['right'] and told == ['route']
  assert not run(4, ON, maneuver=exit_ahead, **free) and not run(8, ON, maneuver=(2300., 'off ramp', 'right'))
  assert not run(4, ROUTE, maneuver=exit_ahead, carState__rightLaneLine=11, **free)
  assert run(8, ON, maneuver=(9000., 'off ramp', 'right'))


def test_one_lane_after_the_other():
  road = Road(radarState__leadOne=lead())
  values, where = NS(get_bool=lambda k: bool(ROUTE.get(k)), get_int=lambda k: int(ROUTE.get(k, 0)), get=lambda k: None), [0]
  sent = []
  for key in ('steeringPressed', 'brakePressed', 'gasPressed'):
    setattr(road['carState'], key, False)
  road['selfdriveState'] = NS(alertSize='none')
  road['driverMonitoringState'] = NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                     visionPolicyState=NS(faceDetected=True, isDistracted=False))
  road.valid = road.seen = dict.fromkeys((*road, 'liveTracks'), True)
  changer = AutoLaneChange(values, sent.append, lambda: road.now)
  changer.rear = True
  changer.belief = NS(reset=lambda: None, update=lambda *_: [float(i == where[0]) for i in range(3)])
  times = []

  def step(sm, now, **_):
    sm.alive = sm.valid = {**sm.valid, 'navInstructionCarrot': True}
    sm.recv_time = dict.fromkeys(sm.valid, now)
    sm['navInstructionCarrot'] = NS(allManeuvers=[], maneuverDistance=1400. - (now - 100) * 20, maneuverType='off ramp', maneuverModifier='right')
    meta = sm['modelV2'].meta
    since = now - times[-1] if times else 99.
    meta.laneChangeState, meta.laneChangeDirection = ('laneChangeStarting', 'right') if 3. < since < 8. else ('off', 'none')
    if 7.9 < since < 8.01:
      where[0] += 1
    if changer.update(sm, now, Way(now, 'motorway', False, 3)) is not None:
      times.append(now)
  road.drive(45, NS(reset=lambda: None, update=step))
  assert len(times) == 2 and times[1] - times[0] > 8 + module.SETTLE and where[0] == 2


def look(lines=(-5.1, -1.7, 1.7, 5.1), probs=(.9, .9, .9, .9), edges=None, state='off', side='none', marks=(10, 10)):
  xs = [0., 50., 100.]
  return NS(laneLines=[NS(x=xs, y=[y] * 3) for y in lines], laneLineProbs=probs, roadEdges=[NS(x=xs, y=[y] * 3) for y in edges or (-9., 9.)],
            roadEdgeStds=[.2, .2], meta=NS(laneChangeState=state, laneChangeDirection=side, leftLaneMark=marks[0], rightLaneMark=marks[1]))


def test_the_lane_is_counted_on_through_changes():
  belief, now = LaneBelief(), 0.
  way = lambda count=4: Way(now, 'motorway', False, count)  # noqa: E731

  def drive(seconds, model, count=4):
    nonlocal now
    for _ in range(round(seconds * 10)):
      now += .1
      chance = belief.update(now, way(count), model)
    return chance
  inner = drive(6, look(probs=(.05, .9, .9, .9), edges=(-2.3, 12.), marks=(21, 10)))
  assert inner[0] > .95
  drive(4, look(state='laneChangeStarting', side='right'))
  second = drive(3, look())
  assert second[1] > .8 and second[0] < .05
  assert drive(3, look(), 5)[0] < .2  # a lane more on the right
  assert belief.update(now + 1, Way(now - 9, 'motorway', False, 4), look()) is None and belief.update(now, Way(now, 'motorway', True, 2), look()) is None


@pytest.mark.parametrize('missing', list(ON))
def test_never_without_its_switch_and_the_rules(missing):
  assert not run(10, {**ON, missing: 0})


@pytest.mark.parametrize('more', [
  {'carState__leftLaneLine': -1, 'carState__rightLaneLine': -1}, {'carState__leftLaneLine': 11, 'carState__rightLaneLine': 11},
  {'carState__leftLaneLine': 20, 'carState__rightLaneLine': 21}, {'carState__brakePressed': True}, {'carState__gasPressed': True},
  {'carState__steeringPressed': True}, {'carControl__longActive': False}, {'radarState__leadOne': lead(40., 31.)},
])
def test_not_over_other_lines_or_against_the_driver(more):
  assert not run(10, **more)


def test_not_in_a_queue_and_not_without_a_rear_radar():
  assert not run(10, carState__vEgo=15., radarState__leadOne=lead(25., 14.))
  assert not run(10, rear=False)


@pytest.mark.parametrize('name,value', [('isDistracted', True), ('lockout', True), ('alertLevel', 'one')])
def test_not_while_the_driver_is_warned(name, value):
  road = Road()
  road['driverMonitoringState'] = NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                     visionPolicyState=NS(faceDetected=True, isDistracted=False))
  state = road['driverMonitoringState']
  setattr(state if hasattr(state, name) else state.visionPolicyState, name, value)
  assert not run(10, road=road)


def test_the_style_decides_how_readily():
  first = {level: (run(20, {**ON, 'DrivingStyles': 1, 'LongitudinalPersonality': level}) or [{'stamp': 0}])[0]['stamp'] for level in (0, 1, 2, 3)}
  assert 0 == first[3] and first[0] < first[1] < first[2]


def test_dashed():
  assert dashed(10) and dashed(15) and not any(dashed(v) for v in (-1, 0, 11, 14, 20, 25, 30))
