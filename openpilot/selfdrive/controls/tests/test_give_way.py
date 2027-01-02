import time
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.controls.lib import give_way as module
from openpilot.selfdrive.controls.lib.give_way import ACCEL, JERK, MOST, GiveWay, gaps, lane_place

DT = .01


def tracks(*rows, fault=False):
  return NS(errors=NS(**dict.fromkeys(module.FAULTS, fault)), hasDisplayData=False,
            points=[NS(measured=True, dRel=d, yRel=-y, vLead=v, radarSource=s) for d, y, v, s in rows])


def model(place=0., width=3.4, prob=.9, std=.1):
  line = lambda y: NS(y=[y])  # noqa: E731
  return NS(laneLines=[line(-5.), line(-width / 2 - place), line(width / 2 - place), line(5.)], laneLineProbs=[.9, prob, prob, .9], laneLineStds=[std] * 4)


class Drive:
  """A car that the driving model holds in the middle of the lane, .3 s late, with our curvature on top."""
  def __init__(self, v=25., width=3.4, usual=0.):
    self.way, self.v, self.width, self.usual = GiveWay(), v, width, usual
    self.y, self.vy, self.now, self.late, self.log = usual, 0., 0., [0.] * 30, []

  def run(self, seconds, around=lambda t, y: (), allowed=True, blocked=(False, False), seen=None):
    for i in range(round(seconds / DT)):
      self.now += DT
      if i % 5 == 0:
        rows = around(self.now, self.y)
        self.way.observe(self.now, .05, self.v, None if rows is None else tracks(*rows), seen or model(self.y, self.width), *blocked)
      extra = self.way.update(DT, self.v, allowed) * self.v ** 2
      self.late.append(-.4 * (self.y - self.usual) - 1.2 * self.vy + extra)
      self.vy += self.late.pop(0) * DT
      self.y += self.vy * DT
      self.log.append((self.y, extra))
    return self


def beside(y, d=-1., v=25., source='corner430'):
  return lambda t, own: ((d, y - own, v, source),)


@pytest.mark.parametrize('v', [12., 25., 36.])
@pytest.mark.parametrize('side', [-1, 1])
def test_it_gives_way_softly_and_returns(side, v):
  drive = Drive(v)
  drive.run(3)
  assert drive.y == 0. and drive.way.curvature == 0.
  drive.run(20, beside(side * 2.55, v=v))
  assert .15 < -side * drive.y <= MOST + .02
  settled = [y for y, _ in drive.log[-500:]]
  assert max(settled) - min(settled) < .04
  drive.run(15)
  assert abs(drive.y) < .02 and drive.way.curvature == 0.
  accels = [a for _, a in drive.log]
  assert max(map(abs, accels)) <= ACCEL + 1e-9
  assert max(abs(b - a) for a, b in zip(accels, accels[1:], strict=False)) <= JERK * DT + 1e-9
  assert max(abs(y) for y, _ in drive.log) < MOST + .05 and all(-side * y > -.05 for y, _ in drive.log)  # never towards it


@pytest.mark.parametrize('around', [
  beside(3.4), beside(-3.4), beside(2.55, d=-12.), beside(2.55, d=9.), beside(2.55, v=0.),  # far enough, not beside, parked
  beside(2.7, d=2., source='frontRadar'), beside(2.55, d=-2., source='native_lead_reference'), lambda t, y: None,
  lambda t, y: ((-1., -2.5 - y, 25., 'corner430'), (-1., 2.5 - y, 25., 'corner430')),                                 # between two
  lambda t, y: ((-1., 2.5, 25., 'corner430'),) if t % 1 < .2 else (),                                                 # a flicker
])
def test_it_stays(around):
  assert all(extra == 0. for _, extra in Drive().run(12, around).log)


@pytest.mark.parametrize('more', [{'allowed': False}, {'blocked': (True, False)}, {'seen': model(prob=.5)}, {'seen': model(std=.4)}, {'seen': model(width=2.5)}])
def test_only_with_a_free_and_visible_lane(more):
  assert all(extra == 0. for _, extra in Drive().run(8, beside(2.55), **more).log)


def test_a_narrow_lane_leaves_less_and_the_line_is_kept():
  drive = Drive(width=2.9).run(15, beside(2.4))
  assert -.17 < drive.y < -.08
  drive = Drive(width=2.9, usual=-.12).run(15, beside(2.4))  # already drives at that side
  assert drive.y > -.12 - .05


def test_two_vehicles_the_middle_between_them():
  drive = Drive().run(15, lambda t, y: ((-1., 2.4 - y, 25., 'corner430'), (-1., -3.1 - y, 25., 'corner430')))
  assert -.25 < drive.y < -.05


def test_the_driver_ends_it_quickly():
  drive = Drive().run(10, beside(2.55))
  assert drive.way.curvature < 0
  drive.run(.3, beside(2.55), allowed=False)
  assert drive.way.curvature == 0. and drive.way.target == 0.


def test_a_lost_or_faulty_radar_ends_it():
  drive = Drive().run(10, beside(2.55))
  drive.run(4, lambda t, y: None)
  assert drive.way.curvature == 0.
  assert gaps(tracks((-1., 2.5, 25., 'corner430'), fault=True), 25.) == (None, None)
  assert gaps(tracks((-1., 2.5, 25., 'corner430'), (.5, -2.4, 25., 'corner235')), 25.) == (None, pytest.approx(.6))


def test_lane_place():
  assert lane_place(model(.2)) == (pytest.approx(.2), pytest.approx(3.4))
  assert lane_place(NS(laneLines=[], laneLineProbs=[], laneLineStds=[])) is None and lane_place(model(float('nan'))) is None


def test_controlsd_only_allows_it_while_the_car_steers_straight_on():
  import ast
  from pathlib import Path
  from openpilot.cereal import car, log
  path = Path(__file__).parents[1] / 'controlsd.py'
  cls = next(n for n in ast.parse(path.read_text(encoding='utf8')).body if isinstance(n, ast.ClassDef) and n.name == 'Controls')
  space = {'car': car, 'log': log, 'DT_MDL': .05, 'DT_CTRL': DT, 'BEND': module.BEND, 'TURNS': module.TURNS, 'time': time, 'bikes_beside': lambda now: [False, False]}
  exec(compile(ast.Module(body=[n for n in cls.body if getattr(n, 'name', '') == 'beside'], type_ignores=[]), str(path), 'exec'), space)

  def seen(lat=True, valid=True, curvature=0., limited=False, lane_change='off', **state):
    asked = []
    way = NS(reset=lambda: asked.append('reset'), observe=lambda *a: asked.append(a[3]), update=lambda dt, v, allowed: asked.append(allowed) or 1e-4)
    sm = type('SM', (dict,), {})(liveTracks='tracks')
    sm.updated, sm.alive, sm.valid = {'modelV2': True}, {'liveTracks': valid}, {'liveTracks': True}
    sm.logMonoTime, sm.all_checks = {'modelV2': 10**9}, lambda names: True
    cs = NS(**{'vEgo': 25., 'canValid': True, 'leftBlinker': False, 'rightBlinker': False, 'steeringPressed': False, 'leftBlindspot': False,
               'rightBlindspot': False, 'gearShifter': car.CarState.GearShifter.drive, **state})
    model_v2 = NS(meta=NS(laneChangeState=getattr(log.LaneChangeState, lane_change)), action=NS(desiredCurvature=curvature))
    value = space['beside'](NS(give_way=way, centre=module.Centre(), sm=sm, steer_limited_by_safety=limited), NS(latActive=lat), cs, model_v2)
    return asked, value
  assert seen() == (['tracks', True], 1e-4) and seen(valid=False)[0] == [None, True] and seen(lat=False) == (['reset'], 0.)
  for more in ({'leftBlinker': True}, {'rightBlinker': True}, {'steeringPressed': True}, {'canValid': False}, {'limited': True}, {'curvature': .003},
               {'lane_change': 'laneChangeStarting'}, {'lane_change': 'preLaneChange'}, {'gearShifter': car.CarState.GearShifter.reverse}):
    assert seen(**more)[0][-1] is False, more


class Crawl:
  """Slow traffic. The driving model keeps the car where it likes to, off the middle."""
  def __init__(self, v, usual):
    self.middle, self.v, self.usual, self.y, self.vy, self.late, self.log = module.Centre(), v, usual, usual, 0., [0.] * 30, []

  def run(self, seconds, bikes, allowed=True):
    for i in range(round(seconds / DT)):
      if i % 5 == 0:
        self.middle.observe(self.v, model(self.y), list(bikes))
      extra = self.middle.update(DT, allowed) * self.v ** 2
      self.late.append(-min(.4, .03 * self.v ** 2) * (self.y - self.usual) - min(1.2, .25 * self.v) * self.vy + extra)
      self.vy += self.late.pop(0) * DT
      self.y += self.vy * DT
      self.log.append((self.y, extra))
    return self


@pytest.mark.parametrize('v', [3., 6., 11.])
@pytest.mark.parametrize('usual', [-.35, .35])
def test_between_motorcycles_the_middle_is_kept(v, usual):
  car = Crawl(v, usual).run(25, (True, True))
  assert abs(car.y) < .85 * abs(usual) and all(y * usual > -.01 for y, _ in car.log)  # nearer to it and never beyond
  settled = [y for y, _ in car.log[-300:]]
  assert max(settled) - min(settled) < .03
  assert max(abs(a) for _, a in car.log) <= ACCEL + 1e-9 and max(abs(a) for _, a in car.log) <= module.SHARPEST * v ** 2 + 1e-9
  assert car.run(3, (False, False)).middle.curvature == 0.


def test_never_towards_the_only_motorcycle_and_only_when_slow():
  away, towards = Crawl(6., .35), Crawl(6., .35)
  assert away.run(10, (False, True)).y < .33 and towards.run(10, (True, False)).y == pytest.approx(.35) and towards.middle.curvature == 0.
  assert Crawl(25., .35).run(5, (True, True)).y == pytest.approx(.35) and Crawl(6., .35).run(5, (True, True), allowed=False).y == pytest.approx(.35)


def test_motorcycles_are_only_believed_while_they_are_fresh(tmp_path):
  import json
  path = tmp_path / 'manners.json'
  assert module.bikes_beside(10., path) == [False, False]
  path.write_text(json.dumps({'time': 9.8, 'bikes': [True, False]}))
  assert module.bikes_beside(10., path) == [True, False] and module.bikes_beside(10.5, path) == [False, False]
  path.write_text(json.dumps({'time': 9.8}))
  assert module.bikes_beside(10., path) == [False, False]
