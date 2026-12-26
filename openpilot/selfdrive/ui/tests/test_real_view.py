import ast
import inspect
import sys
from types import SimpleNamespace as NS
from unittest.mock import Mock

import numpy as np
import pytest

try:
  import msgq.visionipc  # noqa: F401
except ImportError:  # only the names of the streams are needed
  sys.modules['msgq.visionipc'] = NS(VisionStreamType=NS(VISION_STREAM_ROAD=0, VISION_STREAM_DRIVER=1, VISION_STREAM_WIDE_ROAD=2))
from openpilot.common.transformations.camera import view_frame_from_device_frame
from openpilot.selfdrive.ui.onroad import real_view, scene_real

VisionStreamType = real_view.VisionStreamType


class SM(dict):
  def __init__(self, now, **services):
    super().__init__(services)
    self.valid = dict.fromkeys(services, True)
    self.recv_frame = dict.fromkeys(services, 5)
    self.logMonoTime = dict.fromkeys(services, int(now * 1e9))


@pytest.fixture
def setup(monkeypatch):
  now = 100.
  monkeypatch.setattr(real_view, 'time', NS(monotonic=lambda: now + .01))
  monkeypatch.setitem(sys.modules, 'openpilot.selfdrive.ui.onroad.reality_scene',
                      NS(fresh=lambda state, name, seconds, at: state.sm.valid.get(name, False)))
  monkeypatch.setattr(scene_real.RealRoad, 'update', Mock())
  sm = SM(now, modelV2=NS(frameDropPerc=0.), carState=NS(vEgo=10., gearShifter='drive', steeringAngleDeg=0.), liveCalibration=NS(height=[1.4]))
  state = NS(sm=sm, started=True, started_frame=1)
  scene = NS(real=None, seen_vehicles=())
  view = NS(_reality=scene, frame=None, device_camera=None, view_from_calib=view_frame_from_device_frame,
            stream_type=VisionStreamType.VISION_STREAM_ROAD, client=NS(timestamp_eof=int(99.95e9)))

  def picture():
    view.frame = object()
    return 'y', 'uv', (1., 1.)
  view.picture = Mock(side_effect=picture)
  return real_view.RealView(512), view, state, scene


def test_each_new_picture_reaches_the_scene(setup):
  real, view, state, scene = setup
  real.update(view, True, state)
  assert scene.real is real.road
  args = real.road.update.call_args.args
  assert args[2] == pytest.approx(99.95) and args[4:7] == ('y', 'uv', (1., 1.)) and args[7] == 10.
  np.testing.assert_allclose(args[3].shape, (3, 4))
  real.road.show = object()
  view.picture.side_effect = lambda: ('y', 'uv', (1., 1.))  # the same frame again
  real.update(view, True, state)
  assert real.road.update.call_count == 1


def test_reverse_wide_camera_and_other_views(setup):
  real, view, state, scene = setup
  state.sm['carState'].gearShifter = 'reverse'
  real.update(view, True, state)
  assert real.road.update.call_args.args[7] == -10.
  view.stream_type = VisionStreamType.VISION_STREAM_WIDE_ROAD
  real.update(view, True, state)
  assert real.road.update.call_count == 1
  real.update(view, False, state)
  assert scene.real is None and real.road is None


def test_an_overloaded_driving_model_stops_it(setup, monkeypatch):
  real, view, state, scene = setup
  state.sm['modelV2'].frameDropPerc = 30.
  for at in range(5):
    monkeypatch.setattr(real_view, 'time', NS(monotonic=lambda at=at: 100. + at))
    real.update(view, True, state)
  assert real.road.guard.blocked
  before = view.picture.call_count
  real.update(view, True, state)
  assert view.picture.call_count == before


@pytest.mark.parametrize('name', ['onroad', 'mici/onroad'])
def test_the_camera_view_gives_its_picture(name):
  """The class itself needs a window. Its methods are run on a stand-in."""
  from pathlib import Path
  tree = ast.parse((Path(inspect.getfile(real_view)).parents[1] / name / 'cameraview.py').read_text(encoding='utf-8'))
  view_class = next(n for n in tree.body if isinstance(n, ast.ClassDef))
  wanted = [n for n in view_class.body if isinstance(n, ast.FunctionDef) and n.name in ('picture', '_receive', '_upload', '_bind_egl')]
  assert len(wanted) == 4
  space = {'TICI': False, 'rl': Mock(), 'create_egl_image': Mock(return_value='image'), 'bind_egl_image_to_texture': Mock()}
  exec('from __future__ import annotations\n' + '\n'.join(ast.unparse(n) for n in wanted), space)
  frame = NS(width=1344, height=760, stride=1408, uv_offset=4, data=bytearray(8), idx=2, fd=3)
  view = NS(_switching=False, _ensure_connection=lambda: True, frame=None, client=NS(recv=Mock(return_value=frame), is_connected=lambda: True),
            texture_y=NS(width=1408), texture_uv='uv', _texture_needs_update=True, egl_texture=NS(id=9, width=1, height=1), egl_images={})
  for method in ('_receive', '_upload', '_bind_egl'):
    setattr(view, method, lambda method=method: space[method](view))
  assert space['picture'](view) == (view.texture_y, 'uv', (1344 / 1408, 1.))
  assert not view._texture_needs_update
  space['TICI'] = True
  assert space['picture'](view) == (view.egl_texture, None, (1., 1.))
  space['bind_egl_image_to_texture'].assert_called_once_with(9, 'image')
  view.client.recv.return_value, view.client.is_connected = None, lambda: False
  assert space['picture'](view) is None
