import json
from types import SimpleNamespace as Obj

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_objects, scene_yolo_preview
from openpilot.selfdrive.ui.onroad.lane_change_path import LaneChangePath

X = np.arange(0., 62., 2.)


def line(y):
  return Obj(x=X, y=np.full_like(X, y))


def model(direction, phase, frame, shift=0.):
  return Obj(meta=Obj(laneChangeDirection=direction, laneChangeState=phase), frameId=frame,
             laneLines=[line(y+shift) for y in (-5.4, -1.8, 1.8, 5.4)], laneLineProbs=[.8]*4)


@pytest.mark.parametrize('direction,sign', [('left', -1), ('right', 1)])
def test_display_curve(direction, sign):
  curve = LaneChangePath()
  source = np.zeros((len(X), 3))
  source[:, 0] = X
  assert curve.ribbon(model(direction, 'preLaneChange', 1), source) is source
  first = curve.ribbon(model(direction, 'laneChangeStarting', 2), source)
  mid = curve.ribbon(model(direction, 'laneChangeStarting', 13), source)
  assert 0 < sign*first[-1, 1] < sign*mid[-1, 1]
  assert sign*mid[-1, 1] == pytest.approx(3.6)
  assert 0 < sign*mid[8, 1] < 2
  assert not np.any(source[:, 1]) and not np.any(mid[:2, 1])
  for frame, shift in enumerate((-1, -1.75, 1.75, 1, .2), 14):
    y = curve.ribbon(model(direction, 2, frame, sign*shift), source)[:, 1]
    assert sign*y[-1] == pytest.approx(shift+3.6 if shift < 0 else shift)
  curve.ribbon(model(direction, 3, 19, sign*.2), source)
  assert curve.ribbon(model(direction, 3, 35), source) is source
  assert curve.ribbon(model(direction, 0, 36), source) is source


def test_no_invented_target_lane():
  curve = LaneChangePath()
  source = np.zeros_like(X)
  m = model('right', 2, 1)
  m.roadEdges, m.roadEdgeStds = [line(-5), line(2)], [.1, .1]
  assert curve.lateral(m, X, source) is source
  m.roadEdges, m.laneLineProbs = [], [0.]*4
  assert curve.lateral(m, X, source) is source
  m.laneLineStds = [.2]*4
  assert curve.lateral(m, X, source)[-1] == pytest.approx(3.6)


def test_signal_sources_and_expiration(tmp_path, monkeypatch):
  class Messages(dict):
    valid = {'longitudinalPlan': True}
    logMonoTime = {'longitudinalPlan': 10_000_000_000}
    recv_frame = {'longitudinalPlan': 1}

  plan = Obj(trafficState=1)
  sm = Messages(longitudinalPlan=plan)
  packet = tmp_path / 'yolo.json'
  monkeypatch.setattr(scene_yolo_preview, 'PACKET', packet)
  monkeypatch.setattr(scene_objects, 'camera_clock', lambda: 12.1)
  assert scene_objects.signal_hint(sm, 10.1)[0][1] == 'red'
  plan.trafficState = 0
  assert scene_objects.signal_hint(sm, 10.1) == (None, 0)
  box = ['traffic light', 2300, 1000, 3000, 1300]
  row = {'stamp': 10., 'eof': 12_000_000_000, 'lens': 'road', 'imageSize': [640, 360], 'imageBoxes': [box]}
  packet.write_text(json.dumps(row))
  assert scene_objects.signal_hint(sm, 10.1)[0] == (True, 'unknown', .5)
  plan.trafficState = 2
  assert scene_objects.signal_hint(sm, 10.1)[0] == (True, 'green', 5/6)
  plan.signalDetectionSuspended = True
  assert scene_objects.signal_hint(sm, 10.1)[0][1] == 'unknown'
  assert scene_objects.signal_hint(sm, 10.7) == (None, 0)
  packet.write_text(json.dumps(dict(row, lens='wide', imageBoxes=[], wideSignals=[box])))
  assert scene_objects.signal_hint(sm, 10.1)[0][1] == 'unknown'
  monkeypatch.setattr(scene_objects, 'camera_clock', lambda: 12.8)
  assert scene_objects.signal_hint(sm, 10.1) == (None, 0)
  packet.write_text('{')
  assert scene_objects.signal_hint(sm, 10.1) == (None, 0)


@pytest.mark.parametrize('device', ['c3x', 'c4'])
def test_native_dynamic_ribbon_and_signal_model(device, tmp_path, monkeypatch):
  import pyray as rl
  from openpilot.selfdrive.ui.layout_profile import device_layout
  from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene, SIGNAL_COLORS

  scene = RealityScene(device_layout(device), compact_chase=device == 'c4')
  rect = rl.Rectangle(0, 0, 476, 240)
  m = model('left', 2, 4)
  m.position, m.leadsV3, m.roadEdges, m.roadEdgeStds = line(0), [], [], []
  m.laneLineStds = [.1]*4
  first = scene.geometry(rect, m, None)
  m.frameId += 1
  second = scene.geometry(rect, m, None)
  def arrows(faces):
    return [p.x for vs, c in faces if (c.r, c.g, c.b) == (183, 236, 255) for p in vs]
  assert arrows(first) and arrows(first) != arrows(second)
  m.meta.laneChangeState = 0
  assert not arrows(scene.geometry(rect, m, None))
  scene.signal_hint = (False, 'green', 5/6)
  def lit():
    return [c.r << 16 | c.g << 8 | c.b for _, c in scene.geometry(rect, None, None)
            if (c.r << 16 | c.g << 8 | c.b) in SIGNAL_COLORS.values()]
  assert lit() == [SIGNAL_COLORS['green']]
  scene.signals = [(30., 1., 4., True, 'red', .15)]
  assert lit() == [SIGNAL_COLORS['red']]
  packet = tmp_path / 'scene.json'
  monkeypatch.setattr(scene_objects, 'PACKET', packet)
  monkeypatch.setattr(scene_objects, 'camera_clock', lambda: 12.)
  packet.write_text(json.dumps({'unlocatedSignal': False, 'eof': 10_000_000_000, 'bootEof': 12_000_000_000, 'objects': []}))
  scene.signals = scene_objects.read_scene(10., include_signals=True)[3]
  assert scene.signals and not lit()
  assert scene_objects.cockpit_classifications(10.)[2] == list(scene.signals)
  assert not scene_objects.cockpit_classifications(11.)[2]
