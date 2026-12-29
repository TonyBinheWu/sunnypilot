"""Day, night and tunnels of the 3D scene."""
from math import inf

import numpy as np
import pyray as rl
import pytest

from openpilot.selfdrive.ui.onroad import scene_tunnel
from openpilot.selfdrive.ui.onroad.scene_light import SceneLight

DAY, LIT_TUNNEL, NIGHT = 99.2, 85., 10.  # 100 - exposure in percent


class Drive:
  """20 m/s towards a tunnel from `start` to `end`, positions end inside it."""
  def __init__(self, light=DAY, start=100., end=500., sure=True, on_map=True):
    self.scene, self.light, self.now, self.place = SceneLight(), light, 10., 0.
    self.start, self.end, self.sure, self.on_map = start, end, sure, on_map

  def run(self, seconds, light=None, speed=20., position=True):
    self.light = self.light if light is None else light
    for _ in range(round(seconds * 20)):
      self.now += .05
      self.place += speed * .05
      ahead = self.start - self.place, self.end - self.place
      hit = (*ahead, self.sure) if self.on_map and position and ahead[0] < 140 and ahead[1] > 0 else None
      self.scene.update(1, self.now, self.light, speed, hit, position)
    return self.scene


def test_colours_follow_lasting_light_only():
  drive = Drive(on_map=False)
  assert not drive.run(1.).night
  assert not drive.run(2., NIGHT).night  # a bridge
  assert not drive.run(3., DAY).night and drive.scene.value == 0
  assert drive.run(4., NIGHT).night and drive.scene.value == 1
  assert drive.run(5., 95.).night  # dusk in between keeps the colours
  assert drive.run(5., -1).night   # and so does a missing camera
  assert not drive.run(4., DAY).night
  assert Drive(NIGHT, on_map=False).run(.05).value == 1  # right from the first picture


def test_tunnel_by_day_needs_the_map_and_darkness():
  drive = Drive()
  assert drive.run(2.).tunnel[0] == pytest.approx(60, abs=3) and not drive.scene.inside
  drive.run(3.)
  scene = drive.run(1., LIT_TUNNEL, position=False)
  assert scene.inside and scene.night and scene.tunnel[0] < 0
  drive.run(10., position=False)
  assert drive.scene.inside and drive.scene.tunnel[1] == pytest.approx(180, abs=25)
  before = scene.travel
  drive.run(2., speed=0., position=False)
  assert scene.travel == before  # the lamps stand still with the car
  drive.run(1., DAY, position=False)
  assert not scene.night
  drive.run(3., DAY)
  assert not scene.inside and scene.tunnel is None and not scene.night


def test_the_road_above_and_places_without_a_map_show_no_tunnel():
  above = Drive()
  above.run(6.)   # bright all the way over the entrance
  assert not above.scene.inside
  assert above.run(3.).tunnel is None
  assert Drive(sure=False).run(2.).tunnel is None
  dark = Drive(on_map=False)
  dark.run(2.)
  assert dark.run(4., LIT_TUNNEL).night and dark.scene.tunnel is None


def test_tunnel_at_night_ends_where_the_map_says():
  drive = Drive(NIGHT, start=60., end=300.)
  assert drive.run(4., position=True).inside
  assert drive.run(6., position=False).inside
  scene = drive.run(8., position=False)
  assert not scene.inside and scene.night
  long = Drive(NIGHT, start=60., end=inf)
  long.run(4.)
  assert long.run(30., position=False).inside
  long.on_map = False
  assert not long.run(9.).inside  # back on the map, away from any tunnel


def test_the_cockpit_app_follows_what_the_device_shows(tmp_path):
  from openpilot.selfdrive.ui.onroad.scene_light import read_light
  path, scene = tmp_path / 'light.json', Drive(NIGHT, on_map=False).run(1.)
  assert read_light(5., path) is None
  scene.share(5., path)
  assert read_light(5.5, path) == {'night': True, 'tunnel': False, 'ambient': True, 'outside': True, 'span': None}
  assert read_light(9., path) is None  # the device shows something else now
  scene.inside = True
  scene.share(5.6, path)               # a change does not wait
  shown = read_light(5.7, path)
  assert shown['tunnel'] and shown['night'] and shown['ambient']
  path.write_text('[')
  assert read_light(5.7, path) is None


def test_the_driver_chooses_the_colours_and_the_app_still_knows_the_light(tmp_path):
  from openpilot.selfdrive.ui.onroad.scene_light import read_light
  path, scene, now = tmp_path / 'light.json', SceneLight(), 0.
  def run(light, choice, seconds=6.):
    nonlocal now
    for _ in range(round(seconds * 20)):
      now += .05
      scene.update(1, now, light, 10., choice=choice)
    scene.share(now, path)
    return scene.night, read_light(now, path)['ambient']
  assert run(DAY, scene.ALWAYS_NIGHT, .05) == (True, False)
  assert run(DAY, scene.ALWAYS_NIGHT) == (True, False)
  assert run(NIGHT, scene.ALWAYS_DAY) == (False, True)
  assert run(NIGHT, scene.AUTO) == (True, True)
  assert run(DAY, scene.AUTO) == (False, False)


def camera(points):
  scale = 740 / (points[..., 1] + 9.5)
  return np.stack((435 + points[..., 0] * scale, 118 + (4 - points[..., 2]) * scale), axis=-1)


@pytest.mark.parametrize('span', [(45., inf), (6., 40.), (-30., inf), (-inf, 20.), (-90., -11.)])
def test_tunnel_drawing_is_finite_and_bounded(span):
  view = scene_tunnel.TunnelView()
  for travel in (0., 4.4, 1199.9):
    view.shape((-8.5, -9.5, camera), span, travel, 1., False, ([0., 60.], [0., 4.]))
    assert bool(view.runs) == (span[1] > -8)
    if view.runs:
      assert np.isfinite(view.points).all() and len(view.runs) < 260
      assert view.runs[-1][0] + view.runs[-1][1] <= len(view.points)
      assert (view.ground is not None) == (span[0] > 0)
  view.shape(None, None, 0., 0., False)
  assert not view.runs
  view.draw(rl.Rectangle(0, 0, 10, 10), rl.WHITE)  # draws nothing


def test_the_cockpit_app_gets_the_place_of_the_tunnel(tmp_path):
  from openpilot.selfdrive.ui.onroad.scene_light import read_light
  path, drive = tmp_path / 'light.json', Drive(end=inf)
  scene = drive.run(2.)
  scene.share(drive.now, path)
  start, end = read_light(drive.now, path)['span']
  assert start == pytest.approx(scene.tunnel[0], abs=.1) and end == 400
  assert read_light(drive.now + .5, path)['span'][0] == pytest.approx(start - 10, abs=.1)  # it comes nearer until the next one
  drive.run(4., LIT_TUNNEL, position=False)
  scene.share(drive.now, path)
  shown = read_light(drive.now, path)
  assert shown['tunnel'] and shown['span'][0] < 0 and shown['outside'] is False  # daylight waits behind it


def test_the_view_swings_around_the_parked_car_and_back():
  from types import SimpleNamespace as NS
  from openpilot.selfdrive.ui.onroad import scene_models
  from openpilot.selfdrive.ui.onroad.scene_park import ParkedView

  def car(gear, speed=0.):
    return NS(gearShifter=gear, vEgo=speed)

  rect, view = rl.Rectangle(48, 0, 536, 240), ParkedView()
  camera = {'camera_z': -14., 'camera_height': 7.6, 'horizon': 62., 'left': 0., 'top': 0.}
  middle = 3.
  def at(point):
    x, y, _, w = view.screen(rect, middle=middle, **camera) @ np.array([*point, 1.])
    return x / w, y / w
  view.update(car('drive'), .05)
  assert view.way == 0
  driving = scene_models.screen(rect, *camera.values())
  for point in ((0., 0., middle), (1., 1.4, 5.), (-1., .3, .5)):
    x, y, _, w = driving @ np.array([*point, 1.])
    assert at(point) == pytest.approx((x / w, y / w))  # it starts as the driving view
  last = 0.
  for _ in range(40):
    view.update(car('park'), .05)
    assert view.way >= last and all(rect.x < at((x, up, middle + z))[0] < rect.x + rect.width and 0 < at((x, up, middle + z))[1] < rect.height + 4
                                    for x in (-1, 1) for up in (0, 1.6) for z in (-2.4, 2.4))
    last = view.way
  assert view.way == 1 and view.fade == 1
  assert at((0., .5, middle + 2.3))[1] > at((0., .5, middle - 2.3))[1]  # the front is nearer now
  view.update(None, .05)
  assert view.way == 1  # a gap in the car's messages changes nothing
  for _ in range(10):
    view.update(car('drive', 1.), .05)
  assert 0 < view.way < 1
  view.update(car('drive', 5.), .05)
  assert view.way == 0
  view.update(car('park', 3.5), .05)
  assert view.way == 0
