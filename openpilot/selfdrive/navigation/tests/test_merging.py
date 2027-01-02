from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navigation import merge_gap
from openpilot.selfdrive.navigation.auto_lane_change import AutoLaneChange
from openpilot.selfdrive.navigation.lane_belief import Road as Way
from openpilot.selfdrive.navigation.merging import Merging, ends
from openpilot.selfdrive.ui.tests.test_lane_suggestion import Road, lead

MAIN = {'link': False, 'lanes': 4, 'joins': None}


def way(now, kind='motorway', link=True, lanes=None, joins=100.):
  return Way(now, kind, link, lanes, joins=joins)


class Drive:
  def __init__(self):
    self.merging, self.now = Merging(), 100.

  def go(self, seconds, lines, changing=False, speed=20., **road):
    for _ in range(round(seconds * 10)):
      self.now = round(self.now + .1, 3)
      side = self.merging.update(self.now, way(self.now, **road), NS(vEgo=speed, leftLaneLine=lines[0], rightLaneLine=lines[1]), changing)
    return side


def test_from_the_dashed_line_until_we_are_over():
  car = Drive()
  assert car.go(10, (11, 11)) is None and car.go(.4, (10, 11)) is None
  assert car.go(.3, (10, 11)) == 'left' and car.go(4, (10, 11), **MAIN) == 'left'
  assert car.go(4, (10, 10), changing=True, **MAIN) == 'left'
  assert car.go(.2, (10, 10), **MAIN) is None and car.go(9, (10, 11), **MAIN) is None  # not for the next lane as well


def test_the_other_lane_of_the_ramp_is_not_the_main_road():
  car = Drive()
  car.go(10, (11, 11))
  assert car.go(3, (21, 10)) is None and car.go(3, (-1, 10)) is None and car.go(3, (10, 0)) is None


@pytest.mark.parametrize('before,after', [
  ({'joins': 400.}, {'joins': 300.}), ({'joins': None}, {'joins': None}), ({'kind': 'secondary'}, {'kind': 'secondary'}),
  (MAIN, {}), ({}, {'speed': .5}),
])
def test_not_elsewhere(before, after):
  car = Drive()
  car.go(10, (11, 11), **before)
  assert car.go(3, (10, 11), **after) is None


def test_passing_an_exit_is_no_ramp():
  car = Drive()
  car.go(10, (10, 11), **MAIN)
  assert car.go(6, (10, 11)) is None and car.go(10, (10, 11), **MAIN) is None


def test_it_ends_when_the_lane_goes_on():
  car = Drive()
  car.go(10, (11, 11))
  assert car.go(5, (10, 11)) == 'left' and car.go(16, (10, 11), **MAIN) is None
  car = Drive()
  car.go(10, (11, 11))
  assert car.go(1, (10, 11)) == 'left' and car.go(2.5, (10, 10), **MAIN) is None


def camera(near=4., far=4., left=-9., right=3., probs=(.1, .9, .9, .1)):
  """Lines of our lane that is near metres wide here and far metres 60 m ahead, and the edges of the road."""
  line = lambda a, b: NS(x=[0., 5., 60., 100.], y=[a, a, b, b])  # noqa: E731
  return NS(laneLines=[line(-5.5, -5.5), line(-near / 2, near / 2 - far), line(near / 2, near / 2), line(5.5, 5.5)], laneLineProbs=list(probs),
            roadEdges=[line(left, left), line(right, right)])


def car(lines=(2, 11), speed=20., wheel=0.):
  return NS(vEgo=speed, steeringAngleDeg=wheel, leftLaneLine=lines[0], rightLaneLine=lines[1])


def test_a_lane_that_gets_narrower():
  assert ends(camera(6.4, 5.8), car()) == 'left' and ends(camera(4., 3.95), car()) is None
  assert ends(camera(6.4, 5.8, left=-3., right=9.), car((11, 10))) == 'right'
  for no in (car((11, 11)), car((10, 10)), car(speed=8.), car(wheel=-18.)):
    assert ends(camera(6.4, 5.8), no) is None
  assert ends(camera(6.4, 5.8, left=-4.), car()) is None, 'nowhere to go'
  assert ends(camera(6.4, 5.8, probs=(.1, .4, .9, .1)), car()) is None and ends(NS(), car()) is None


def follow(seconds, model, vehicle, road, merging=None, now=100., changing=False):
  merging = merging or Merging()
  for _ in range(round(seconds * 10)):
    now += .1
    side = merging.update(now, way(now, **road) if road is not None else None, vehicle, changing, model)
  return side, merging, now


def test_also_where_the_road_itself_loses_a_lane():
  road = {**MAIN, 'lanes': 3}
  assert follow(.3, camera(3.7, 3.2), car(), road)[0] is None
  side, merging, now = follow(1., camera(3.7, 3.2), car(), road)
  assert side == 'left'
  assert follow(3., camera(3.5, 3.5), car((10, 11)), road, merging, now, changing=True)[0] == 'left'
  side, _, now = follow(.5, camera(3.5, 3.5), car((10, 11)), road, merging, now + 3)
  assert side is None and follow(5., camera(3.7, 3.2), car(), road, merging, now)[0] is None  # once
  assert follow(3., camera(3.7, 3.2), car(), road, merging, now + 40)[0] == 'left'
  assert follow(3., camera(3.7, 3.2), car(), {**road, 'kind': 'residential'})[0] is None and follow(3., camera(3.7, 3.2), car(), None)[0] is None


def test_the_map_and_the_open_side_tell_it_before_any_dashed_line():
  _, merging, now = follow(10., camera(left=-3.), car((11, 11)), {'joins': 240.})
  assert follow(2., camera(left=-3.), car((11, 11)), {'joins': 120.}, merging, now)[0] is None  # a barrier between us and the road
  assert follow(1., camera(left=-9.), car((11, 11)), {'joins': 155.}, merging, now + 2)[0] == 'left'  # 8 s ahead at 72 km/h
  _, merging, now = follow(10., camera(left=-9.), car((11, 11)), {'joins': 300.})
  assert follow(2., camera(left=-9.), car((11, 11)), {'joins': 200.}, merging, now)[0] is None


def test_a_jam_does_not_end_it():
  slow = car((10, 11), speed=3.)
  _, merging, now = follow(10., camera(), car((11, 11), speed=3.), {'joins': 90.})
  assert follow(60., camera(), slow, {'joins': 20.}, merging, now)[0] == 'left'


def merge(values, seconds=8, **more):
  """(presses, what was told with the signal, speeds) from the dashed line on."""
  road = Road(radarState__leadOne=lead(), **more)
  car = road['carState']
  for key in ('steeringPressed', 'brakePressed', 'gasPressed'):
    setattr(car, key, more.get('carState__' + key, False))
  car.leftLaneLine = car.rightLaneLine = 11
  road['selfdriveState'] = NS(alertSize='none')
  road['driverMonitoringState'] = NS(dm2Disabled=False, cameraUnavailable=False, lockout=False, alertLevel='none',
                                     visionPolicyState=NS(faceDetected=True, isDistracted=False))
  road.valid = road.seen = road.alive = road.recv_time = dict.fromkeys((*road, 'liveTracks'), True)
  sent, signals, speeds, start = [], [], [], road.now
  params = NS(get_bool=lambda k: bool(values.get(k)), get_int=lambda k: int(values.get(k, 0)), get=lambda k: None)
  changer = AutoLaneChange(params, sent.append, lambda: road.now, signals.append, speeds.append)
  changer.rear = True

  def step(sm, now, **_):
    if now - start > 10:
      car.leftLaneLine = 10
    changer.update(sm, now, way(now))
  road.drive(10 + seconds, NS(reset=lambda: None, update=step))
  return sent, signals, speeds


RULES = {'LaneLineCheck': 3, 'LaneChangeRearGuard': 1}
TURNS = {'CanfdBlinkerKick': 1, 'Ev6NavSignal': 1}


def test_with_its_switch_the_lane_change_may_use_the_signal():
  sent, signals, _ = merge({**RULES, 'NavLaneChange': 1})
  assert not sent and len(signals) > 20 and all(row['side'] == 'left' and row['go'] for row in signals)


@pytest.mark.parametrize('values,more', [(TURNS, {}), ({**RULES, 'NavLaneChange': 1}, {'carControl__longActive': False}),
                                         ({**RULES, 'NavLaneChange': 1}, {'carState__brakePressed': True})])
def test_otherwise_it_only_signals(values, more):
  sent, signals, _ = merge(values, **more)
  assert not sent and len(signals) > 20 and not any(row['go'] for row in signals)


def test_without_any_switch_nothing():
  assert merge({**TURNS, 'Ev6NavSignal': 0}) == ([], [], [])


def test_only_a_fresh_word_moves_the_car(tmp_path):
  from openpilot.selfdrive.car.parked_indicator import merge_wanted
  from openpilot.selfdrive.carrot.bluetooth.model import atomic_json
  assert merge_wanted(10., tmp_path) == ''
  for row, now, side in (({'time': 10., 'side': 'left', 'go': True}, 10.3, 'left'), ({'time': 10., 'side': 'left', 'go': True}, 11., ''),
                         ({'time': 10., 'side': 'left', 'go': False}, 10.1, ''), ({'time': 10., 'side': 'left'}, 10.1, ''),
                         ({'time': 10., 'side': 'up', 'go': True}, 10.1, ''), ({'time': 12., 'side': 'left', 'go': True}, 10.1, '')):
    atomic_json(tmp_path / 'merge.json', row)
    assert merge_wanted(now, tmp_path) == side, row


def test_the_speed_that_opens_a_gap(tmp_path):
  place = lambda d: (-1.8, -5.2)  # noqa: E731
  beside, ahead, far = (-3., -3.5, 4.), (5., -3.5, 4.), (30., -3.5, 4.)
  assert merge_gap.speed([beside], place, 5.) == pytest.approx(4. - merge_gap.FALL_BACK)
  assert merge_gap.LEAST < merge_gap.speed([ahead], place, 5.) < 4. and merge_gap.speed([far], place, 5.) is None
  assert merge_gap.speed([(-3., -3.5, .5)], place, 2.) == merge_gap.LEAST
  for rows, v in (([(-3., 3.5, 4.)], 5.), ([(-12., -3.5, 4.)], 5.), ([(-3., -3.5, None)], 5.), ([beside], 20.), ([(-3., -3.5, 25.)], 5.), ([], 5.)):
    assert merge_gap.speed(rows, place, v) is None
  assert merge_gap.speed([beside], None, 5.) is None
  path = tmp_path / 'speed.json'
  merge_gap.tell(2.5, 10., path)
  assert merge_gap.cap_kph(10.5, path) == 9. and merge_gap.cap_kph(11.5, path) == 0. and merge_gap.cap_kph(10.5, tmp_path / 'none') == 0.
  merge_gap.tell(None, 10., path)
  assert merge_gap.cap_kph(10.5, path) == 0.


def jam(gaps, traffic=4., seconds=60.):
  """Drives beside a queue that moves with traffic m/s. gaps: m between its vehicles from the front on. Returns (s until a place is free, lowest speed)."""
  from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import CARS, needed
  place, car = (lambda d: (-1.8, -5.2)), merge_gap.CAR
  rears = [6.]  # of the vehicles, in m from our front bumper
  for gap in gaps:
    rears.append(rears[-1] - gap - car)
  speed, since, lowest = traffic, None, traffic
  for step in range(round(seconds * 10)):
    # The front radar measures the rear of those ahead, the corner radars the middle of those beside and behind
    rows = [(rear if rear > 0 else rear + car / 2, -3.5, traffic) for rear in rears]
    cap = merge_gap.speed(rows, place, speed)
    wish = traffic + 2. if cap is None else cap
    speed = max(0., speed + max(-1., min(.8, 1.5 * (wish - speed))) * .1)
    lowest = min(lowest, speed)
    rears = [rear + (traffic - speed) * .1 for rear in rears]
    ahead = min((d for d, *_ in rows if d > 0), default=99.)
    behind = max((d for d, *_ in rows if d <= 0), default=-99.)
    free = ahead > 6. and -behind - CARS > needed(traffic - speed, speed, True)
    since = None if not free else step if since is None else since
    if since is not None and step - since >= 5:
      return step * .1, lowest
  return None, lowest


def test_beside_a_queue_it_finds_the_gap_that_is_large_enough():
  for traffic, gap in ((2.5, 18.), (4., 18.), (7., 27.)):  # the faster the longer
    found, lowest = jam([5., 5., gap, 5., 5.], traffic)
    assert found is not None and found < 45. and lowest >= merge_gap.LEAST - 1e-6, traffic


def test_it_never_goes_into_one_that_is_too_small():
  assert jam([5.] * 40)[0] is None


def road(gaps, traffic, start=0., beside=-3., seconds=14., behind=None):
  """Above a jam: drives beside vehicles at traffic m/s with gaps in m between them, from the front on. start: m/s that we are faster at first.
  Returns (s until the lane change would begin, lowest speed, hardest braking)."""
  from openpilot.selfdrive.controls.lib.desire_lib.lane_guard import CARS, needed
  place, v, now = (lambda d: (-1.8, -5.2)), traffic + start, 100.
  rears = [beside]
  for gap in gaps:
    rears.append(rears[-1] - gap - merge_gap.CAR)
  rears.insert(0, beside + 60.)
  fit, lowest, hardest, own = merge_gap.Fitting(), v, 0., v
  for i in range(round(seconds / .1)):
    now += .1
    rows = [(d, -3.5, traffic) for d in rears] + ([] if behind is None else [(behind, 0., v)])
    # As the lane change itself wants it: 6 m to the one ahead, and who comes from behind far enough away
    if all(d >= 6. or -d - CARS >= needed(traffic - v, v) for d in rears):
      return i * .1, lowest, hardest
    if i % 2 == 0:
      cap = fit.update(now, rows, place, v)
    a = max(-1., min(0., 1.5 * ((own if cap is None else cap) - v)))  # as upstream_planner.EASING
    v += a * .1
    rears = [d + (traffic - v) * .1 for d in rears]
    lowest, hardest = min(lowest, v), min(hardest, a)
  return None, lowest, hardest


@pytest.mark.parametrize('traffic', [15., 20., 25., 30.])
def test_above_a_jam_it_eases_off_and_lets_the_one_beside_us_go_first(traffic):
  found, lowest, hardest = road([60., 60.], traffic)
  assert found is not None and found < 8. and lowest >= traffic - 3.01 and hardest >= -1.2
  # Without it we would stay beside that vehicle until the lane is over
  assert lowest < traffic - 1.


def test_above_a_jam_it_does_nothing_without_need_or_hope():
  # He passes us by himself, nobody is there, or the gaps are too short: the speed stays
  assert road([60.], 24., start=-5.)[1] == 19.
  assert road([80.], 24., beside=45.)[:2] == (0., 24.)
  found, lowest, _ = road([8., 8., 8., 8., 8., 8.], 22.)
  assert found is None and lowest == 22.
  # Somebody close behind us in our own lane: only the smaller step
  assert road([60., 60.], 22., behind=-12.)[1] >= 22. - 1.51


def test_the_speed_is_told_above_a_jam_as_well(tmp_path):
  path = tmp_path / 'speed.json'
  merge_gap.tell(20., 10., path)
  assert merge_gap.cap_kph(10.5, path) == 72.
  merge_gap.tell(60., 10., path)
  assert merge_gap.cap_kph(10.5, path) == 0.
  fit, place = merge_gap.Fitting(), lambda d: (-1.8, -5.2)
  assert fit.update(1., [(-3., -3.5, 4.)], place, 5.) == merge_gap.speed([(-3., -3.5, 4.)], place, 5.)
  assert fit.update(1., [(-3., -3.5, 20.)], None, 20.) is None and fit.update(1., [], place, 50.) is None
