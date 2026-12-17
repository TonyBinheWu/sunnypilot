from types import SimpleNamespace as Obj

import pyray as rl
import pytest

from openpilot.selfdrive.ui.layout_profile import device_layout
from openpilot.selfdrive.ui.onroad.chase_zoom import ChaseZoom
from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene, VehicleStamp


def test_pinch_is_consumed_through_last_release():
  zoom = ChaseZoom()
  zoom.bounds = rl.Rectangle(100, 0, 1000, 600)

  def touch(slot, x, action='move'):
    return zoom.event(Obj(slot=slot, pos=rl.Vector2(x, 300.), left_pressed=action == 'down', left_released=action == 'up'))

  assert not touch(0, 60, 'down')
  assert not zoom.fingers
  assert not touch(0, 200, 'down')
  assert not touch(0, 500, 'up')
  assert not touch(0, 200, 'down')
  assert touch(1, 400, 'down')
  assert touch(1, 480) and zoom.factor == pytest.approx(1.4)
  assert touch(1, 600) and zoom.factor == 1.6
  assert touch(0, 550) and zoom.factor == .6
  assert touch(1, 600, 'up')
  assert touch(0, 550, 'up')
  assert not zoom.fingers and not zoom.consumed


def test_zoom_buttons_and_cancel():
  zoom = ChaseZoom()
  zoom.bounds = rl.Rectangle(0, 0, 600, 600)
  zoom.buttons = [rl.Rectangle(i*100, 0, 80, 80) for i in range(3)]

  def tap(x, dx=0):
    assert zoom.event(Obj(slot=0, pos=rl.Vector2(x, 20), left_pressed=True, left_released=False))
    assert zoom.event(Obj(slot=0, pos=rl.Vector2(x+dx, 20), left_pressed=False, left_released=True))

  tap(220)
  assert zoom.factor == pytest.approx(1.1)
  tap(220, 40)
  assert zoom.factor == pytest.approx(1.1)
  tap(120)
  assert zoom.factor == 1.
  tap(20)
  assert zoom.factor == pytest.approx(.9)


@pytest.mark.parametrize('compact', [True, False])
def test_camera_follows_ego_and_keeps_body_visible(compact):
  rect = rl.Rectangle(0, 0, 476, 240) if compact else rl.Rectangle(462, 0, 1638, 1020)
  scene = RealityScene(device_layout('c4' if compact else 'c3x'), compact_chase=compact)
  scene.vehicle_texture = Obj(id=1)

  def ego(factor):
    scene.zoom = factor
    faces = scene.geometry(rect, None, None, car_ok=True)
    return next(f.destination for f in faces if isinstance(f, VehicleStamp))

  home = ego(1.)
  for factor in (.6, .9, 1.2, 1.6):
    box = ego(factor)
    assert box.width == pytest.approx(home.width * (1 if compact else factor))
    assert box.x + box.width/2 == pytest.approx(home.x + home.width/2)
    assert 0 < box.y < box.y+box.height <= rect.height
