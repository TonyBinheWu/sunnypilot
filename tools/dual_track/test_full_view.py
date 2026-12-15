import math
import os
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS, SHAPE, _gather, grid, replay_inputs, road_context
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from .etcw_tw.full_view import IMAGE, periphery, side_view
from .full_view import pairs, radar_points


@pytest.mark.parametrize('size', SENSORS)
@pytest.mark.parametrize('expanded', [False, True])
def test_nv12_layout_and_padding(size, expanded):
  w, h = size
  stride, rows, uv_rows, _ = get_nv12_info(w, h)
  def frame(value):
    y = np.zeros((rows + uv_rows, stride), dtype=np.uint8)
    y[:h, :w] = value
    y[rows:rows+h//2, :w:2] = value + 1
    y[rows:rows+h//2, 1:w:2] = value + 2
    return y.ravel()
  warp = CameraWarp(size, [0, -.03, .01], padded=True, expanded=expanded)
  result = warp(frame(31), frame(71))
  assert result.shape == (SHAPE if expanded else (2, 6, 128, 256))
  for i, base in enumerate((31, 71)):
    assert np.all(result[i, :4] == base)
    assert np.all(result[i, 4] == base+1)
    assert np.all(result[i, 5] == base+2)


@pytest.mark.parametrize('size', SENSORS)
def test_sampling_geometry(size):
  width, height = size
  for wide, side in enumerate((29 if width == 1344 else 18, 54)):
    x, y = grid(width, wide)
    focal, center = (455., 151.8) if wide else (910., 47.6)
    row = np.argmin(np.abs(y[:, 256]-center))
    assert np.degrees(np.arctan((256-x[row, 0])/focal)) == pytest.approx(side, abs=.01)
    assert np.diff(x, axis=1).min() > .99 and np.diff(y, axis=0).min() > .99
    assert x[row, 257] - x[row, 256] == pytest.approx(1., abs=.001)
  warp = CameraWarp(size, [0., 0., 0.])
  for idx in warp.indices:
    assert idx.min() >= 0 and idx.max() < width*height*3//2
    assert np.all(idx[5] == idx[4]+1)
    # Axis coupling can shift an adjacent column to the previous source row.
    assert np.all(idx[1] // width >= idx[0] // width)
    assert np.all(idx[2] % width >= idx[0] % width)


def test_reject_bad_inputs():
  for size, rpy in [((1928, 760), [0]*3), ((1344,760), [np.nan, 0., 0.]), ((1344,760), [0., 0.])]:
    with pytest.raises(ValueError):
      CameraWarp(size, rpy)
  warp = CameraWarp((1344,760), [0]*3)
  frame = np.zeros(warp.length, np.uint8)
  with pytest.raises(ValueError):
    warp(frame, frame[:-1])


def test_context_limits_order_and_padding():
  pts = [(0,0,1,0), (150,0,0,1), (10,15,0,1), (2,0,np.nan,0), (6,-1,-4,np.nan), (5,0,3,1)]
  values = road_context(15, pts)
  np.testing.assert_allclose(values[:12], [.5, 1, .05, 0, .1, 1, 1, .06, -.1, -4/30, 0, 1])
  assert not values[12:].any()
  assert not road_context(np.nan, []).any()
  assert road_context(12, pts, 1).item() == 12
  assert road_context(45, pts, 1).item() == 0
  tracks = road_context(0, [(i,0,0,0) for i in range(55,0,-1)])
  np.testing.assert_allclose(tracks[2::5], np.arange(1,33)/100)
  assert not radar_points(SimpleNamespace(valid=False, liveTracks=None))


def test_contract():
  images = np.zeros(SHAPE, np.uint8)
  inputs = {'new_img': (SHAPE,'uint8','AMD'), 'fidx': ((1,),'float32','AMD'), 'speed_limit': ((1,162),'float32','AMD')}
  meta = {'view': 'foveated'}
  for n in range(1,7):
    result = replay_inputs(meta, inputs, images, fidx=n)
    assert result['fidx'].item() == n and result['speed_limit'].shape == (1,162)
  for override in ({'new_img': ((2,6,128,256),'uint8','AMD')}, {'state_img_q': ((2,5,6,128,256),'uint8','AMD')},
                   {'speed_limit': ((2,),'float32','AMD')}, {'fidx': ((1,),'float16','AMD')}):
    with pytest.raises(ValueError):
      replay_inputs(meta, inputs | override, images)
  with pytest.raises(ValueError):
    replay_inputs({}, inputs, images)
  for n in (0,7,True):
    with pytest.raises(ValueError):
      replay_inputs(meta, inputs, images, fidx=n)


def test_alignment_and_freshness():
  def event(kind, t, **data):
    return SimpleNamespace(which=lambda: kind, logMonoTime=t, valid=True, **{kind: SimpleNamespace(**data)})
  now = 2_000_000_000
  start = [event('gpsLocation', now, hasFix=True, latitude=24., longitude=121.),
           event('liveCalibration', now, calStatus='calibrated', rpyCalib=[0]*3),
           event('navInstruction', now + 10, speedLimit=22.)]
  def image(wide, stamp, frame=1):
    return event('wideRoadEncodeIdx' if wide else 'roadEncodeIdx', stamp, frameId=frame, segmentId=0, timestampEof=stamp)
  assert pairs(start + [image(False, now), image(True, now+100)])[0][-1] == 0
  for a, b in [(image(False, now), image(True, now, 2)), (image(False, now), image(True, now+10_000_001)),
               (image(False, now-1), image(True, now)), (image(False, now+600_000_000), image(True, now+600_000_000))]:
    assert not pairs(start + [a,b])
  with pytest.raises(ValueError):
    pairs(start + [image(False, now)]*2)


@pytest.mark.skipif(os.getenv('FULL_VIEW_CROSS') != '1', reason='requires LLVM 20 and tinymesa')
@pytest.mark.parametrize('size', SENSORS)
@pytest.mark.parametrize('padded', [False, True])
@pytest.mark.parametrize('backend', ['AMD', 'QCOM'])
@pytest.mark.parametrize('shape', [SHAPE, IMAGE])
def test_cross_compile(backend, padded, size, shape):
  from tinygrad import UOp, dtypes
  from tinygrad.codegen import to_program
  from tinygrad.helpers import Target
  from tinygrad.renderer.llvmir import AMDLLVMRenderer
  from tinygrad.renderer.nir import IR3Renderer

  renderer = AMDLLVMRenderer(Target('AMD', arch='gfx1200')) if backend == 'AMD' else IR3Renderer(Target('QCOM', arch='a630'))
  n = math.prod(shape[1:])
  size_bytes = CameraWarp(size, [0]*3, padded=padded).length
  ast = _gather(UOp.placeholder((n,), dtypes.uint8, 0), UOp.placeholder((size_bytes,), dtypes.uint8, 1),
                UOp.placeholder((n,), dtypes.int32, 2))
  binary = to_program(ast, renderer).src[-1].arg
  assert isinstance(binary, bytes) and len(binary) > 0
  if backend == 'AMD':
    assert binary.startswith(b'\x7fELF') and b'gfx1200' in binary


@pytest.mark.skipif(os.getenv('FULL_VIEW_CUDA') != '1', reason='desktop parity check')
@pytest.mark.parametrize('size', SENSORS)
@pytest.mark.parametrize('padded', [False, True])
@pytest.mark.parametrize('remap', [None, periphery, side_view])
def test_desktop_gpu(size, padded, remap):
  config = {'expanded': False, 'periphery': remap} if remap else {}
  rpy = [.01, -.021, -.028]
  cpu = CameraWarp(size, rpy, padded=padded, **config)
  gpu = CameraWarp(size, rpy, padded=padded, device='CUDA', **config)
  frames = np.random.default_rng(42).integers(0, 256, (2, cpu.length), dtype=np.uint8)
  frames.setflags(write=False)
  np.testing.assert_array_equal(cpu(*frames), gpu(*frames))
