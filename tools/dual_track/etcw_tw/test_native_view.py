import os
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.modeld.sunny_context import speed_input
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from . import native_view as nv
from .parking_audit import examine


def test_fit_uses_all_cells_and_requires_data():
  fit = nv.SpatialFit()
  with pytest.raises(ValueError, match='no paired'):
    fit.solve()
  rng = np.random.default_rng(1)
  x = rng.standard_normal((1, 1024, 11, 16)).astype(np.float16)
  expected = rng.standard_normal((176, 128))*.01
  y = (x.reshape(1024, 176) @ expected).reshape(1, 1024, 8, 16)
  fit.add(x, y)
  weights = fit.solve()
  assert weights.dtype == np.float16
  assert np.linalg.norm(weights-expected) < .04*np.linalg.norm(expected)
  with pytest.raises(ValueError, match='activation'):
    fit.add(x[:, :, :8], y)
  x.flat[0] = np.nan
  with pytest.raises(ValueError, match='activation'):
    fit.add(x, y)


def test_native_image_history():
  onnx = pytest.importorskip('onnx')
  helper = onnx.helper
  image = helper.make_tensor_value_info('new_img', 2, [2, 6, 128, 256])
  prev = helper.make_tensor_value_info('state_img_q', 2, [2, 5, 6, 128, 256])
  after = helper.make_tensor_value_info('next_state_img_q', 2, [2, 5, 6, 128, 256])
  shape = onnx.numpy_helper.from_array(np.array([1, 12, 128, 256], dtype=np.int64), name='val_47')
  net = helper.make_model(helper.make_graph([], 'test', [image, prev], [after], initializer=[shape]))
  nv.extend(net)
  assert [[d.dim_value for d in v.type.tensor_type.shape.dim] for v in (*net.graph.input, *net.graph.output)] == [
    list(nv.SHAPE), [2, 5, 6, 176, 256], [2, 5, 6, 176, 256]]
  assert onnx.numpy_helper.to_array(net.graph.initializer[0]).tolist() == [1, 12, 176, 256]
  with pytest.raises(ValueError, match='packing'):
    nv.extend(net)


def test_near_field_and_reverse_remain_separate():
  def car(t, gear):
    state = NS(canValid=True, canTimeout=False, vEgo=-1. if gear == 'reverse' else 1., gearShifter=gear)
    return NS(valid=True, which=lambda: 'carState', logMonoTime=t, carState=state)

  def tracks(t, distances):
    points = [NS(dRel=d, yRel=0., vRel=0., aRel=0., radarSource='corner180') for d in distances]
    msg = NS(errors=NS(to_dict=dict), points=points)
    return NS(valid=True, which=lambda: 'liveTracks', logMonoTime=t, liveTracks=msg)

  report = examine([car(0, 'drive'), tracks(1, list(range(34))), car(2, 'reverse'), tracks(3, [-1, 0]),
                    car(4, 'park'), tracks(5, []), tracks(200_000_000, [1])])
  assert report['drive']['packed_corner_points'] == 32 and report['drive']['over_capacity'] == 1
  assert report['drive']['messages_in_front_window'] == 1
  assert report['reverse']['messages_with_negative_d'] == 1 and report['reverse']['packable_messages'] == 0
  assert report['park']['messages'] == 1 and report['park']['points'] == 0


@pytest.mark.skipif(not os.getenv('PARKING_RLOG'), reason='requires a private parking recording')
def test_fresh_parking_tracks_in_road_context():
  path = Path(os.environ['PARKING_RLOG'])

  class Messages(dict):
    valid = {'liveTracks': True}
    alive = {'liveTracks': True}
    logMonoTime = {}

  sm = Messages()
  samples = 0
  for event in nv.scenes.events(path):
    if event.which() != 'liveTracks' or not event.valid:
      continue
    now = event.logMonoTime
    sm.logMonoTime['liveTracks'] = now
    sm['liveTracks'] = event.liveTracks
    vector = speed_input(sm, now, 162, vision_only=False)
    assert vector.shape == (162,) and np.isfinite(vector).all()
    assert not speed_input(sm, now, 162, vision_only=True).any()
    assert not speed_input(sm, now+150_000_001, 162, vision_only=False).any()
    samples += int(vector[6::5].any())
  assert samples > 0


@pytest.mark.parametrize('size', [(1344, 760), (1928, 1208)])
@pytest.mark.parametrize('padded', [False, True])
@pytest.mark.parametrize('rpy', [(0., 0., 0.), (.01, -.023, .014)])
def test_aligned_center_preserves_both_cameras_and_chroma(size, padded, rpy):
  ref = nv.CameraWarp(size, rpy, expanded=False, periphery=nv.dual_view, padded=padded)
  full = nv.CameraWarp(size, rpy, expanded=False, periphery=nv.aligned_view, padded=padded)
  assert full.shape == nv.SHAPE
  for a, b in zip(ref.indices, full.indices, strict=True):
    np.testing.assert_array_equal(a, b[:, 32:160])
    assert 0 <= b.min() and b.max() < full.length
    assert b[0, 0, 128] < a[0, 0, 128]
    # The C3X road image can already reach the sensor edge after calibration.
    stride = get_nv12_info(*size)[0] if padded else size[0]
    assert b[0, -1, 128]//stride > a[0, -1, 128]//stride or a[0, -1, 128]//stride >= size[1]-2


def test_no_vertical_inversion():
  y, x = np.indices((256, 512), dtype=np.float32)
  with pytest.raises(ValueError, match='invalid camera projection|folded'):
    nv.aligned_view((1344, 760), False, x, y[::-1])


@pytest.mark.skipif(os.getenv('FULL_VIEW_CUDA') != '1', reason='desktop parity check')
@pytest.mark.parametrize('size', [(1344, 760), (1928, 1208)])
@pytest.mark.parametrize('padded', [True, False])
def test_aligned_desktop_gpu(size, padded):
  config = {'expanded': False, 'periphery': nv.aligned_view, 'padded': padded}
  cpu = nv.CameraWarp(size, [.01, -.023, .014], **config)
  gpu = nv.CameraWarp(size, [.01, -.023, .014], device='CUDA', **config)
  frames = np.random.default_rng(42).integers(0, 256, (2, cpu.length), dtype=np.uint8)
  np.testing.assert_array_equal(cpu(*frames), gpu(*frames))


def test_research_cross_check_rejects_vehicle(monkeypatch, tmp_path):
  from openpilot.common import device_inference
  from . import cross_check
  monkeypatch.setattr(device_inference, 'PHYSICAL', True)
  with pytest.raises(RuntimeError, match='desktop only'):
    cross_check.compile_graph(tmp_path/'absent.onnx', tmp_path)
