from math import cos, degrees, radians, sin

import pytest

from openpilot.selfdrive.ui import parking_guide as pg
from openpilot.selfdrive.ui.onroad.scene_parked import FREE, MARKED, NEAREST, TAKEN, Row

CAR = pg.Car(16., 2.9)


class World:
  """A row of spaces beside a lane. The true car is a bicycle model; the guide only gets what the real one would get."""
  def __init__(self, side='right', lateral=3.6, along=-4., yaw=0., width=2.5, scale=1., bias=0., states=None, sensor=None, grip=1.):
    self.sign = 1 if side == 'right' else -1
    self.x, self.y, self.yaw = along, self.sign * lateral, self.sign * yaw  # rear axle, y to the left, the space is at y < 0 on the right
    self.width, self.scale, self.bias, self.angle = width, scale, bias, 0.
    self.states = states or {0: NEAREST, 1: TAKEN, -1: TAKEN}
    self.now, self.guide = 10., pg.ParkingGuide(CAR)
    self.speed, self.gear = 0., 'drive'
    self.grip, self.sensor, self.least = grip, sensor, 9.  # (scale, offset in rad/s) of the yaw rate sensor

  def spaces(self):
    """Corners from the camera, forward and right, as the map of the device tells them."""
    found = {}
    for number, state in self.states.items():
      corners = []
      for a, b in ((-.5, 0), (-.5, -5.2), (.5, -5.2), (.5, 0)):
        wx, wy = (number + a) * self.width, self.sign * b
        dx, dy = wx - self.x, wy - self.y
        fx, fy = dx * cos(self.yaw) + dy * sin(self.yaw), -dx * sin(self.yaw) + dy * cos(self.yaw)
        corners.append((fx + CAR.axle, -fy))
      found[number + 10] = Row(corners, state)
    return found

  def tick(self, dt=.1):
    d = self.speed * dt
    turn = d * CAR.curve(self.angle) * self.grip
    self.x, self.y, self.yaw = self.x + d * cos(self.yaw + turn / 2), self.y + d * sin(self.yaw + turn / 2), self.yaw + turn
    self.now += dt
    turned = None if self.sensor is None else turn * self.sensor[0] + self.sensor[1] * dt * (self.speed != 0)
    self.guide.update(self.now, self.speed * self.scale, self.angle + self.bias, self.gear, self.spaces(), turned)
    true = pg.Pose(self.sign * self.y, -self.sign * self.x, pg.wrap(self.yaw - radians(90) * self.sign))
    for u, v in CAR.outline(true):
      if u < -pg.EDGE:
        self.least = min(self.least, self.width / 2 + pg.BESIDE - abs(v))

  def follow(self, limit=3000, lock_rate=250.):
    """A driver who does what the screen says, and nothing else."""
    told = []
    for _ in range(limit):
      say = self.guide.shared([0] * 6)
      if say['phase'] is None:
        return told
      if not told or told[-1] != say['phase']:
        told.append(say['phase'])
      if say['phase'] == 'forward':
        self.gear = 'drive' if say['left'] > 0 else 'reverse'
        self.speed = 0. if abs(say['left']) <= .15 else .6 if say['left'] > 0 else -.6
        self.angle -= max(-25, min(25, self.angle))
      elif say['phase'] == 'turn':
        self.gear, self.speed = 'drive', 0.
        if say['steady']:
          self.speed = .5
        else:
          self.angle += max(-25, min(25, say['target'] - self.angle))
      elif say['phase'] == 'swing':
        self.speed = .5 if say['left'] > .1 else 0.
      elif say['phase'] in ('steer', 'straighten'):
        self.speed = 0.
        if not say['steady']:
          self.angle += max(-lock_rate * .1, min(lock_rate * .1, say['target'] - self.angle))
        elif say['phase'] == 'steer':
          self.gear, self.speed = 'reverse', -.5
        else:
          self.angle -= max(-25, min(25, self.angle))
      elif say['phase'] == 'back':
        self.speed = -.5
        if not say['steady']:
          self.angle += max(-25, min(25, say['target'] - self.angle))
      elif say['phase'] == 'straight':
        self.speed = -.4
      else:
        self.speed, self.gear = 0., 'park'
      self.tick()
    raise AssertionError(f'never ended: {told}')

  def final(self):
    """How far off the middle of the space and how crooked, m and degrees."""
    nose_out = radians(90) * self.sign
    return abs(self.x), abs(degrees(pg.wrap(self.yaw - nose_out))), self.sign * self.y


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('lateral', [3.6, 4., 5.])
@pytest.mark.parametrize('yaw', [-.03, 0., .2])
def test_who_follows_it_ends_in_the_middle_of_the_space(side, lateral, yaw):
  world = World(side, lateral, yaw=yaw, along=-3.)
  assert world.guide.start(10, world.spaces())
  say = world.guide
  assert pg.side_of(say.pose) == side
  told = world.follow()
  assert told[0] == 'forward' and told[-1] == 'done' and world.guide.ended == 'parked'
  off, crooked, deep = world.final()
  assert off < .3 and crooked < 4 and deep == pytest.approx(pg.stand(CAR, 5.2), abs=.3)


@pytest.mark.parametrize('scale,bias', [(1.02, 0.), (.98, 0.), (1., 5.), (1., -5.)])
def test_small_errors_of_speed_and_steering_angle_stay_small(scale, bias):
  world = World(scale=scale, bias=bias)
  assert world.guide.start(10, world.spaces())
  world.follow()
  off, crooked, _ = world.final()
  assert world.guide.ended == 'parked' and off < .4 and crooked < 6


@pytest.mark.parametrize('side', ['left', 'right'])
@pytest.mark.parametrize('lateral,yaw', [(2.6, 0.), (2.8, 0.), (3., -.1), (3.1, 0.)])
def test_too_close_for_one_arc_the_nose_swings_out_first(side, lateral, yaw):
  world = World(side, lateral, yaw=yaw, along=0., sensor=(1., 0.))
  pose, width, depth = pg.place(world.spaces()[10].corners, CAR)
  assert pg.straight_on(pose, width, depth, CAR) == 'near'
  assert world.guide.start(10, world.spaces())
  told = world.follow()
  assert [x for x in told if x in ('turn', 'swing', 'steer', 'back')][:4] == ['turn', 'swing', 'steer', 'back']
  off, crooked, _ = world.final()
  assert world.guide.ended == 'parked' and off < .3 and crooked < 4 and world.least > .1


def test_the_nose_swings_away_from_the_row():
  for side, sign in (('left', -1), ('right', 1)):
    world = World(side, 2.8, along=0.)
    way = pg.plan(*pg.place(world.spaces()[10].corners, CAR), CAR)
    assert way.bend * sign > 0 and way.curve * sign < 0 and way.swing <= pg.LANE


@pytest.mark.parametrize('lateral', [2.8, 3.8])
@pytest.mark.parametrize('scale,offset', [(1.02, 0.), (.98, 0.), (1., .0008), (1., -.0008)])
def test_the_yaw_sensor_may_be_a_little_wrong(lateral, scale, offset):
  world = World(lateral=lateral, along=0., sensor=(scale, offset))
  assert world.guide.start(10, world.spaces())
  world.follow()
  off, crooked, _ = world.final()
  assert world.guide.ended == 'parked' and off < .4 and crooked < 6 and world.least > .05


def test_the_sensor_corrects_a_car_that_turns_less_than_its_wheel_says():
  errors = {}
  for sensor in (None, (1., 0.)):
    world = World(along=0., sensor=sensor, grip=.9)
    assert world.guide.start(10, world.spaces())
    try:
      world.follow()
      errors[sensor] = world.final()[1]
    except AssertionError:
      errors[sensor] = 90.
  assert errors[(1., 0.)] < 5 and errors[(1., 0.)] + 3 < errors[None]


def test_a_sensor_that_makes_no_sense_is_not_believed():
  world = World(along=0., sensor=(-1., 0.))
  assert world.guide.start(10, world.spaces())
  world.follow()
  assert world.guide.ended == 'parked' and world.final()[0] < .3


def test_the_wheel_goes_to_the_side_of_the_space():
  for side, sign in (('left', 1), ('right', -1)):
    world = World(side)
    world.guide.start(10, world.spaces())
    world.guide.phase = 'steer'
    way = world.guide.pose
    assert pg.plan(way, 2.5, 5.2, CAR).curve * sign > 0


def test_the_way_in_never_touches_the_neighbours():
  for lateral in (3.3, 3.6, 4.2, 5.):
    world = World(lateral=lateral)
    pose, width, depth = pg.place(world.spaces()[10].corners, CAR)
    way = pg.plan(pose, width, depth, CAR)
    for here in pg.path(pose.drive(way.first, 0), way, 80):
      assert all(u >= -pg.EDGE or abs(v) < width / 2 + pg.BESIDE - .15 for u, v in CAR.outline(here))


@pytest.mark.parametrize('kind,why', [({'lateral': 1.5}, 'near'), ({'width': 1.7}, 'narrow'), ({'yaw': -1.3}, 'angle'), ({'along': -14.}, 'far')])
def test_what_does_not_work_is_told(kind, why):
  world = World(**kind)
  assert world.guide.offer(world.spaces()) == [] and world.guide.reason == why
  assert not world.guide.start(10, world.spaces())


def test_only_spaces_that_were_seen_free_are_offered():
  world = World(along=0., states={0: MARKED, 1: TAKEN, 2: FREE, -1: TAKEN})
  assert world.guide.offer(world.spaces()) == [12]
  assert not world.guide.start(10, world.spaces()) and world.guide.phase is None


def test_a_car_in_the_space_ends_it():
  world = World(along=-6.)
  assert world.guide.start(10, world.spaces())
  world.states[0] = TAKEN
  world.tick()
  assert world.guide.ended == 'taken'


def test_it_ends_without_data_and_when_we_drive_on():
  world = World()
  world.guide.start(10, world.spaces())
  world.tick()
  world.guide.update(world.now + 2, 0., 0., 'drive', world.spaces())
  assert world.guide.ended == 'lost'
  world = World()
  world.guide.start(10, world.spaces())
  world.speed = 5.
  world.tick()
  assert world.guide.ended == 'fast' and world.guide.shared(None)['phase'] is None


def test_wrong_wheel_while_backing_leads_to_a_second_try():
  world = World()
  world.guide.start(10, world.spaces())
  while world.guide.phase != 'back':
    say = world.guide.shared([0] * 6)
    world.speed = .5 if say['phase'] == 'forward' and say['left'] > .15 else 0.
    if say['phase'] == 'steer':
      world.gear, world.speed, world.angle = 'reverse', -.5, say['target']
    world.tick()
  world.angle = 0.
  for _ in range(15):
    world.tick()
  assert world.guide.phase == 'forward' and world.guide.shared([0] * 6)['left'] > 0
  world.follow()
  assert world.guide.ended == 'parked' and world.final()[0] < .3


def test_something_near_behind_us_counts_while_backing_only():
  world = World()
  world.guide.start(10, world.spaces())
  world.tick()
  assert not world.guide.shared([0, 0, 0, 0, 3, 0])['close'] and world.guide.shared([0, 3, 0, 0, 0, 0])['close']
  world.guide.phase = 'back'
  assert world.guide.shared([0, 0, 0, 3, 0, 0])['close'] and not world.guide.shared(None)['close']
