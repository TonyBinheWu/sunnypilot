import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS
from openpilot.sunnypilot.modeld_v2.tw_runtime import FullViewInference
from openpilot.sunnypilot.modeld_v2.tw_view import IMAGE_BYTES, CameraSampler, side_view


def transforms(size, rpy):
  dc = DEVICE_CAMERAS[SENSORS[size]]
  return {name: get_warp_matrix(np.array(rpy, np.float32), cam.intrinsics, wide).astype(np.float32)
          for name, cam, wide in (('img', dc.fcam, False), ('big_img', dc.ecam, True))}


@pytest.mark.parametrize('size', SENSORS)
def test_live_sample_matches_replay(size):
  sampler = CameraSampler(*size)
  rng = np.random.default_rng(11)
  frames = {name: rng.integers(0, 256, sampler.length + 128, np.uint8) for name in ('img', 'big_img')}
  for rpy in ([0, 0, 0], [.01, -.02, .025], [0, 0, 0]):
    matrices = transforms(size, rpy)
    stock = CameraWarp(size, rpy, padded=True, expanded=False)
    expected = CameraWarp(size, rpy, padded=True, expanded=False, periphery=side_view)
    for _ in range(2):
      frames['big_img'] ^= 1
      out = sampler.sample(frames, matrices)
      compact = sampler.sample({name: raw[:sampler.length] for name, raw in frames.items()}, matrices)
      for name in out:
        np.testing.assert_array_equal(compact[name], out[name])
      np.testing.assert_array_equal(np.stack(list(out.values())), expected(*frames.values()))
      assert sum(x.nbytes for x in out.values()) == IMAGE_BYTES
      np.testing.assert_array_equal(sampler.maps[0], stock.indices[0])
      assert not np.array_equal(sampler.maps[1], stock.indices[1])
    matrices['img'].fill(0)
    with pytest.raises(ValueError):
      sampler.sample(frames, matrices)
    with pytest.raises(ValueError):
      sampler.sample(dict(frames, big_img=frames['big_img'][:100]), transforms(size, rpy))


def test_startup_budget(monkeypatch):
  from openpilot.sunnypilot.modeld_v2 import tw_runtime
  clock = [0.]
  monkeypatch.setattr(tw_runtime, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
  gpu = SimpleNamespace(error_state=SimpleNamespace(host=SimpleNamespace(view=lambda fmt: [0])))
  for duration in (.042, .055):
    def run(*args, duration=duration):
      clock[0] += duration
    probe = SimpleNamespace(sampler=SimpleNamespace(size=(1344, 760)), run=run)
    if duration < .05:
      FullViewInference.check_cadence(probe, {}, gpu)
    else:
      with pytest.raises(RuntimeError, match='20 Hz'):
        FullViewInference.check_cadence(probe, {}, gpu)


@pytest.mark.skipif(not os.getenv('ETCW_MODEL'), reason='requires original ETCW file')
def test_compact_graph_and_native_input_contract():
  from openpilot.common import sunny_models
  from openpilot.sunnypilot.modeld_v2.frame_fusion import frame_part
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts

  path = Path(os.environ['ETCW_MODEL'])
  assert sunny_models.digest(path) == sunny_models.catalog()[sunny_models.ETCW_TW]['sha256']
  parts, extras = read_parts(str(path))
  raw, data = parts['run']
  header, blob = frame_part(None, parts, extras)['run']
  check = header['check']
  assert check['outputs'] == raw['check']['outputs']
  assert header['input_names'] == ['host', 'state_desire_q', 'state_feat_q', 'state_img_q']
  assert header['calls'][0]['kind'] == 'copy' and len(header['calls']) == 1 + len(raw['calls'])
  sample = blob[slice(*check['inputs'][0][1]['data'])]
  assert len(sample) == IMAGE_BYTES + 512 == header['inputs'][0]['numel']
  inputs = {k[0]: data[slice(*spec['data'])] for k, spec, _ in raw['check']['inputs']}
  for name, idx in [('desire', 128), ('traffic_convention', 256), ('action_t', 384), ('new_img', 512)]:
    assert sample[idx:idx+len(inputs[name])] == inputs[name]
  image_slot = next(x['slot'] for x in raw['inputs'] if x['name'] == 'new_img')
  for orig, merged in zip(raw['calls'], header['calls'][1:], strict=True):
    for src, dst in zip(orig['args'], merged['args'], strict=True):
      if src.get('input') == image_slot:
        assert dst['offset'] == 512 and dst['nbytes'] == IMAGE_BYTES and dst['buffer'] == len(header['buffers'])-1


def stock_warp(raw, size, matrix):
  """warp_perspective_tinygrad and frames_to_tensor of compile_modeld.py in float32, for one camera."""
  from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
  (w, h), (stride, rows, _, _) = size, get_nv12_info(*size)

  def warp(plane, m, width, height, pitch, columns, lines, step=1):
    y, x = np.mgrid[:lines, :columns].astype(np.float32)
    sx, sy, sw = (m[i, 0]*x + m[i, 1]*y + m[i, 2] for i in range(3))
    column, line = (np.clip(np.rint(v/sw), 0, limit-1).astype(int) for v, limit in ((sx, width), (sy, height)))
    return plane[line*pitch + column*step]

  luma = warp(raw, matrix, w, h, stride, 512, 256)
  chroma = matrix * np.array([[1, 1, .5], [1, 1, .5], [2, 2, 1]], np.float32)
  u, v = (warp(raw[stride*rows + i:], chroma, w//2, h//2, stride, 256, 128, 2) for i in range(2))
  return np.stack([luma[::2, ::2], luma[1::2, ::2], luma[::2, 1::2], luma[1::2, 1::2], u, v])


@pytest.mark.parametrize('size', SENSORS)
def test_compact_etcw_sends_the_pixels_of_the_stock_warp(size):
  from openpilot.common import sunny_models
  from openpilot.selfdrive.modeld.local_gpu_warp import only_sampling_boundary_differences
  from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
  entry = sunny_models.catalog()[sunny_models.ETCW_COMPACT]
  assert entry['sha256'] == sunny_models.catalog()[sunny_models.ETCW]['sha256'] and entry['big']
  sampler = CameraSampler(*size, view=entry['camera_view'])
  assert 8 * IMAGE_BYTES < 2 * sampler.length  # what goes over USB
  rng = np.random.default_rng(3)
  raw = rng.integers(0, 256, (2, sampler.length), np.uint8)
  different = 0
  for rpy in [[0, 0, 0], *rng.uniform([-.03, -.08, -.08], [.03, .08, .08], (12, 3))]:
    matrices = transforms(size, rpy)
    actual = np.stack(list(sampler.sample({'img': raw[0], 'big_img': raw[1]}, matrices).values()))
    expected = np.stack([stock_warp(raw[i], size, m) for i, m in enumerate(matrices.values())])
    different += np.count_nonzero(actual != expected)
    # Only pixels exactly between two others may round to the other neighbour.
    assert only_sampling_boundary_differences(actual, expected, raw.reshape(-1), 0, sampler.length, get_nv12_info(*size), size, list(matrices.values()))
  assert different < 13 * actual.size * 1e-4


@pytest.mark.skipif(not shutil.which('cc'), reason='needs a C compiler')
def test_native_stock_map_is_the_numpy_map(tmp_path, monkeypatch):
  from openpilot.sunnypilot.modeld_v2 import tw_view
  from openpilot.sunnypilot.modeld_v2.foveation import projection_indices
  source, library = Path(tw_view.STOCK_MAP).with_name('stock_map.c'), tmp_path / 'libstock_map.so'
  subprocess.run(['cc', '-O3', '-ffp-contract=off', '-Wall', '-Wshadow', '-Werror', '-fPIC', '-shared', str(source), '-o', str(library), '-lm'], check=True)
  monkeypatch.setattr(tw_view, 'STOCK_MAP', library)
  tw_view._native_map.cache_clear()
  try:
    assert tw_view._native_map() is not None
    rng = np.random.default_rng(7)
    for size in SENSORS:
      angles = [[0, 0, 0], *rng.uniform([-.03, -.08, -.08], [.03, .08, .08], (30, 3)), *rng.uniform(-.6, .6, (10, 3))]
      for matrix, wide in [(m, bool(i)) for rpy in angles for i, m in enumerate(transforms(size, rpy).values())]:
        expected, clipped = projection_indices(size, wide, matrix, True, False, None)
        actual, share = tw_view.stock_indices(size, wide, matrix)
        np.testing.assert_array_equal(actual, expected)
        assert share == pytest.approx(clipped) and actual.dtype == np.intp
    for bad in (np.zeros((3, 3)), np.full((3, 3), np.nan), [[1, 0, 0], [0, 1, 0], [0, -.01, 1]]):
      with pytest.raises(ValueError):
        tw_view.stock_indices(size, False, np.array(bad, np.float32))
  finally:
    tw_view._native_map.cache_clear()


@pytest.mark.parametrize('size', SENSORS)
def test_etcw_2144_sampling(size):
  from openpilot.sunnypilot.modeld_v2.foveation import etcw_grid, grid, projection_indices
  from openpilot.sunnypilot.modeld_v2.tw_view import IMAGE_SHAPE
  sampler = CameraSampler(*size, view='etcw2144')
  frames = {name: np.arange(sampler.length, dtype=np.uint8) for name in ('img', 'big_img')}
  for rpy in (np.zeros(3), [.01, -.015, .01]):
    matrices = transforms(size, rpy)
    outputs = sampler.sample(frames, matrices)
    actual_pair = np.stack(list(outputs.values()))
    assert actual_pair.shape == IMAGE_SHAPE
    replay = CameraWarp(size, rpy, padded=True, expanded=False, etcw2144=True)
    np.testing.assert_array_equal(actual_pair, replay(*frames.values()))
    assert sum(a.nbytes for a in outputs.values()) == IMAGE_BYTES
    for i, name in enumerate(frames):
      wide = bool(i)
      x, y = etcw_grid(size[0], wide)
      assert np.all(np.diff(x, axis=1) > 0) and np.all(np.diff(y, axis=0) > 0)
      stock, _ = projection_indices(size, wide, matrices[name], True, False, None)
      actual = sampler.maps[i]
      np.testing.assert_array_equal(stock[:,16:88,64:192], actual[:,16:88,64:192])
      assert not np.array_equal(stock, actual)
      assert actual.min() >= 0 and actual.max() < sampler.length
      assert actual.dtype == np.intp
      for axis, full, base in zip((x,y), grid(size[0], wide, compact=True), grid(size[0], wide, False), strict=True):
        np.testing.assert_allclose(axis[0,0], base[0,0] + (.25 if wide else .125)*(full[0,0]-base[0,0]))
      with pytest.raises(ValueError, match='conflicting'):
        projection_indices(size, wide, matrices[name], True, True, None, etcw2144=True)
    frames['img'] ^= 255
    again = sampler.sample(frames, matrices)
    np.testing.assert_array_equal(again['img'], outputs['img'] ^ 255)
    np.testing.assert_array_equal(again['big_img'], outputs['big_img'])


@pytest.mark.parametrize('value,expected', [(1,1), (3,3), (6,6), (7,3), (0,3), (True,3), (None,3)])
def test_declared_fidx_only(value, expected):
  from openpilot.common.sunny_models import model_fidx
  from openpilot.sunnypilot.modeld_v2.inference import Inference
  class Done(Exception):
    pass
  def end():
    raise Done
  inputs = {'desire': np.zeros(8), 'action_t': np.zeros((1, 2))}
  adapter = SimpleNamespace(numpy_inputs=inputs, copy_frames=lambda x: None, _desire_key='desire', _road_key='img',
                            _wide_key='big_img', is_native=True, _vision_input_names=[], run=end)
  runner = Inference(adapter, {'generation': 11, 'big': True})
  runner.fidx = model_fidx(SimpleNamespace(get=lambda key, return_default: value))
  assert runner.fidx == expected
  def invoke():
    runner.run({}, {'img': None, 'big_img': None}, {'desire_pulse': np.zeros(8), 'action_t': [.3, .875]})
  with pytest.raises(Done):
    invoke()
  assert 'fidx' not in inputs
  inputs['fidx'] = np.zeros((1,1), np.float32)
  with pytest.raises(Done):
    invoke()
  assert inputs['fidx'].item() == expected
  np.testing.assert_array_equal(inputs['action_t'], [[.3, .875]])
  inputs['fidx'] = np.zeros(2, np.float32)
  with pytest.raises(ValueError, match='FIDX'):
    invoke()


@pytest.mark.parametrize('size', SENSORS)
def test_etcw2144_real_warmup_and_invalid_projection(size):
  from openpilot.sunnypilot.modeld_v2.tw_runtime import startup_transforms
  sampler = CameraSampler(*size, view='etcw2144')
  tf = startup_transforms(size)
  frames = {name: np.zeros(sampler.length, np.uint8) for name in tf}
  for _ in range(3):
    assert sum(x.nbytes for x in sampler.sample(frames, tf).values()) == IMAGE_BYTES
  # Identity would place a large part of the wide view off the sensor.
  with pytest.raises(ValueError, match='projection'):
    sampler.sample(frames, dict(tf, big_img=np.eye(3, dtype=np.float32)))
  sampler.sample(frames, tf)


@pytest.mark.skipif(not os.getenv('ETCW_MODEL'), reason='requires original ETCW file')
def test_etcw2144_real_packet_and_parser():
  from openpilot.common import sunny_models
  from openpilot.sunnypilot.modeld_v2.frame_fusion import frame_part
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts
  from openpilot.sunnypilot.modeld_v2.model_adapters import NativeTinygradAdapter
  from openpilot.sunnypilot.modeld_v2.tw_runtime import startup_transforms
  from tinygrad import Tensor

  entry = sunny_models.catalog()[sunny_models.ETCW_FOVEATED]
  path = Path(os.environ['ETCW_MODEL'])
  assert sunny_models.digest(path) == entry['sha256']
  parts, extras = read_parts(str(path))
  header, blob = frame_part(None, parts, extras)['run']
  assert not {'fidx', 'speed_limit'}.intersection(extras['input_specs'])
  assert extras['input_specs']['state_img_q'][0] == (2, 5, 6, 128, 256)
  for group in ('input_specs', 'output_specs'):
    extras[group] = {k: (shape, dtype, 'CPU') for k, (shape, dtype, _) in extras[group].items()}

  class Reference:
    input_names = ['host']

    def __call__(self, host, output_buffers, **states):
      assert host.numel() == IMAGE_BYTES + 512
      for out, spec in zip(output_buffers.values(), header['check']['outputs'], strict=True):
        array = np.frombuffer(blob[slice(*spec['data'])], dtype=spec['dtype']).reshape(spec['shape']).copy()
        out.assign(Tensor(array, device='CPU')).realize()

  size = (1344, 760)
  sampler = CameraSampler(*size, view=entry['camera_view'])
  adapter = NativeTinygradAdapter({**extras, 'run': Reference()}, *size, 'CPU', 'CPU', 'CPU', sampled_frame_size=IMAGE_BYTES//2)
  engine = FullViewInference(adapter, entry, sampler)
  tf = startup_transforms(size)
  frames = {k: np.arange(sampler.length, dtype=np.uint8) for k in tf}
  result = engine.run(frames, tf, dict(desire_pulse=np.zeros(8), action_t=[.3, .875], traffic_convention=[1., 0.]))
  assert result['action'].shape == (1, 2)
  reference = CameraWarp(size, np.zeros(3), padded=True, expanded=False, etcw2144=True)
  assert adapter.frames.tobytes() == reference(*frames.values()).tobytes()
  engine.reset()
  assert not adapter.packed_input.any()
