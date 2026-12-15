import os
from pathlib import Path

import numpy as np
import pytest

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from .decoder import SHAPE
from .full_view import CENTER, IMAGE, STOCK_FROM, artifact, periphery, views, window
from .paired import PairedETCW


@pytest.mark.parametrize('size', SENSORS)
@pytest.mark.parametrize('rpy', ([0., 0., 0.], [.015, -.025, .02], [-.012, .04, -.04]))
def test_geometry(size, rpy):
  (normal, tw), stats = views(size, rpy, 'NP')
  w, h = size
  for i, name in enumerate(('road', 'wide')):
    assert stats[name+'_x_span_ratio'] > 1.05 and stats[name+'_y_span_ratio'] > 1.
    assert tw.clipped[i] <= normal.clipped[i]
    old, new = normal.indices[i], tw.indices[i]
    assert 0 <= new.min() and new.max() < w*h*3//2
    y, x = CENTER
    np.testing.assert_array_equal(old[:, y, x], new[:, y, x])
    # Monotone along each axis, including across interleaved Y plane boundaries.
    luma = new[:4].reshape(2, 2, 128, 256).transpose(2, 1, 3, 0).reshape(256, 512)
    assert np.min(np.diff(luma % w, axis=1)) >= 0
    assert np.min(np.diff(luma // w, axis=0)) >= 0
    assert np.all(new[4] % 2 == 0) and np.all(new[5] == new[4]+1)
  with pytest.raises(ValueError):
    CameraWarp(size, rpy, periphery=periphery)


@pytest.mark.parametrize('size', SENSORS)
def test_camera_order_and_padding(size):
  w, h = size
  stride, rows, uv_rows, _ = get_nv12_info(w, h)
  config = {'expanded': False, 'periphery': periphery}
  tight = CameraWarp(size, [0]*3, **config)
  aligned = CameraWarp(size, [0]*3, padded=True, **config)
  rng = np.random.default_rng(561)
  raw = rng.integers(0, 256, (2, 3*h//2, w), dtype=np.uint8)
  padded = np.zeros((2, rows+uv_rows, stride), np.uint8)
  padded[:, :h, :w] = raw[:, :h]
  padded[:, rows:rows+h//2, :w] = raw[:, h:]
  pixels = tight(*raw.reshape(2, -1))
  assert pixels.shape == IMAGE and pixels.dtype == np.uint8
  np.testing.assert_array_equal(aligned(*padded.reshape(2, -1)), pixels)
  for i in range(2):
    np.testing.assert_array_equal(pixels[i], raw[i].ravel()[tight.indices[i]])


@pytest.mark.parametrize('field', [0, 1, 6, 7])
def test_no_history_across_gaps(field):
  seq = [[i, i, (), 0, [], 0., i+100, 50_000_000*i] for i in range(200)]
  assert window(seq, 164) == seq[18:182]
  seq[99][field] += 100_000_000 if field == 7 else 1
  assert window(seq, 164) == []
  assert len(window(seq, 90)) == 90


@pytest.mark.parametrize('size', SENSORS)
@pytest.mark.parametrize('rpy', ([0., 0., 0.], [.015, -.025, .02], [-.012, .04, -.04]))
@pytest.mark.parametrize('profile', ['dual', 'etcw2144'])
def test_stock_lower_nv12(size, rpy, profile):
  (_, original_tw), before = views(size, rpy, 'NP', **{profile: True})
  (base, candidate), after = views(size, rpy, 'NP', stock_lower=True, **{profile: True})
  raw = np.random.default_rng(894).integers(0, 256, (2, base.length), np.uint8)
  stock, tw, protected = (warp(*raw) for warp in (base, original_tw, candidate))
  for i, name in enumerate(('road', 'wide')):
    key = name+'_lower_changed_fraction'
    start = STOCK_FROM[i] // 2
    assert after[key] == 0 and before[key] > 0
    assert np.any(stock[i, :, start:] != tw[i, :, start:])
    np.testing.assert_array_equal(stock[i, :, start:], protected[i, :, start:])
    assert np.any(stock[i, :, :start] != protected[i, :, :start])
    luma = candidate.indices[i][:4].reshape(2, 2, 128, 256).transpose(2, 1, 3, 0).reshape(256, 512)
    assert np.min(np.diff(luma % size[0], axis=1)) >= 0
    assert np.min(np.diff(luma // size[0], axis=0)) >= 0


def test_stock_lower_requires_profile():
  with pytest.raises(ValueError, match='require TW'):
    views((1344, 760), [0.]*3, 'NP', stock_lower=True)


def test_cli_profiles_help():
  import subprocess
  import sys
  command = [sys.executable, '-m', 'tools.dual_track.etcw_tw.full_view', '--help']
  help_text = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, check=True, text=True, timeout=30).stdout
  assert '--stock-lower' in help_text and '25%' in help_text


@pytest.mark.parametrize('profile', ['dual', 'etcw2144'])
def test_lower_through_warmup_and_calibration_change(profile, tmp_path, monkeypatch):
  from contextlib import nullcontext
  from . import full_view as fv
  (tmp_path / 'complete.json').write_text('{"route_group":"test"}')
  monkeypatch.setattr(fv, 'artifact', lambda model: 1)
  monkeypatch.setattr(fv, 'verify', lambda folder: 'test')
  monkeypatch.setattr(fv, 'events', lambda path: [])
  monkeypatch.setattr(fv, 'dimensions', lambda path: (1344, 760))
  seq = [[i, i, (.01 if i >= 75 else 0., 0., 0.), 0, [], 0., i, 50_000_000*i] for i in range(fv.WARMUP+2)]
  monkeypatch.setattr(fv, 'pairs', lambda events, with_timing: seq)
  frame = np.random.default_rng(1).integers(0, 256, 1344*760*3//2, np.uint8)
  monkeypatch.setattr(fv, 'stream', lambda *args: nullcontext(lambda: frame))

  class CheckInputs:
    backend = 'test'
    metrics = ['fixture']

    def reset(self):
      self.calls = 0

    def compare(self, a, b):
      self.calls += 1
      for i, start in enumerate(STOCK_FROM):
        assert np.array_equal(a[i, :, start//2:], b[i, :, start//2:])
      return [0.]

  engine = CheckInputs()
  report = fv.evaluate([tmp_path], None, count=2, engine=engine, stock_lower=True, **{profile: True})
  assert report['stock_lower'] and report[profile] and report['scored_pairs'] == 2
  assert engine.calls == fv.WARMUP+2
  assert report['mean']['road_lower_changed_fraction'] == report['mean']['wide_lower_changed_fraction'] == 0


def test_histories_are_independent_and_reset():
  # Host stand-in to exercise queue ownership only. No AMD model inference.
  runner = PairedETCW.__new__(PairedETCW)
  runner.history, runner.fixed = [], {}
  runner.inputs = {'new_img': (IMAGE, 'uint8', 'AMD')}
  runner.outputs = {'outputs': (SHAPE, 'float32', 'AMD'), 'next_state_feat_q': ((1,), 'float32', 'AMD')}
  runner.check = lambda: None
  class Buffer:
    def __init__(self, values):
      self.values = values

    def numpy(self):
      return self.values

  def step(new_img, state_feat_q, output_buffers):
    assert not np.shares_memory(state_feat_q.values, output_buffers['next_state_feat_q'].values)
    value = state_feat_q.values[0] + new_img.values.flat[0]
    output_buffers['next_state_feat_q'].values[:] = value
    output_buffers['outputs'].values[:, 2062] = value
  runner.upload, runner.run = Buffer, step
  runner.reset()
  a, b = np.ones(IMAGE, np.uint8), np.full(IMAGE, 3, np.uint8)
  for i in range(1, 9):
    assert runner.compare(a, b) == (2*i, 0., 0., 0.)
  runner.reset()
  assert runner.compare(a, a) == (0., 0., 0., 0.)
  with pytest.raises(ValueError):
    runner.compare(a[:, :, :-1], b)


def test_reject_wrong_model(tmp_path):
  path = tmp_path/'invalid.bin'
  path.write_bytes(b'invalid model')
  with pytest.raises(ValueError, match='wrong ETCW'):
    artifact(path)


@pytest.mark.skipif('ETCW_MODEL' not in os.environ, reason='requires original ETCW artifact')
def test_original_artifact():
  assert artifact(Path(os.environ['ETCW_MODEL'])) == 21


@pytest.mark.parametrize('size', SENSORS)
def test_fraction_control(size):
  for fraction in (-.1, np.nan, 1.1):
    with pytest.raises(ValueError):
      views(size, [0]*3, 'NP', fraction)
  (stock, control), _ = views(size, [0]*3, 'NP', 0.)
  np.testing.assert_array_equal(stock.indices, control.indices)
  _, part = views(size, [0]*3, 'NP', .25)
  _, full = views(size, [0]*3, 'NP', 1.)
  for name in ('road', 'wide'):
    assert 1. < part[name+'_x_span_ratio'] < full[name+'_x_span_ratio']


@pytest.mark.skipif(not all(os.getenv(k) for k in ('ETCW_MODEL', 'ETCW_ONNX')), reason='requires CUDA and matched original exports')
def test_desktop_history_control():
  # Use a fresh process so the earlier tinygrad CUDA tests cannot change ORT's active CUDA context.
  import subprocess
  import sys
  subprocess.run([sys.executable, '-c', """
from pathlib import Path
import os
import numpy as np
from tools.dual_track.etcw_tw.paired import PairedONNX, SceneONNX
from tools.dual_track.etcw_tw.full_view import views
from openpilot.sunnypilot.modeld_v2.helpers import read_parts
model = Path(os.environ['ETCW_MODEL'])
runner = PairedONNX(model, Path(os.environ['ETCW_ONNX']))
runner.reset()
parts, _ = read_parts(str(model))
header, blob = parts['run']
spec = next(v for k, v, _ in header['check']['inputs'] if k == ['new_img'])
frame = np.frombuffer(blob[slice(*spec['data'])], dtype=spec['dtype']).reshape(spec['shape'])
for _ in range(10):
  np.testing.assert_array_equal(runner.compare(frame, frame), np.zeros(4))
# Replay independent histories with identical weights, both host and CUDA-resident.
scene = SceneONNX.__new__(SceneONNX)
scene.__dict__.update(vars(runner))
scene.reset(4)
runner.reset(4)
scene.set_long_time(.875)
runner.set_long_time(.875)
for _ in range(3):
  for lane in range(4):
    image = np.roll(frame, 3*lane, axis=-1)
    expected = runner.step(lane, image)
    actual = scene.step(lane, image)
    for head in ('action', 'lead_prob', 'plan'):
      np.testing.assert_allclose(expected[head], actual[head], atol=1e-5, rtol=1e-5)
for size in ((1928, 1208), (1344, 760)):
  runner.reset()
  (a, b), _ = views(size, [0]*3, 'NP')
  raw = np.random.default_rng(31).integers(0, 256, (2, a.length), np.uint8)
  result = np.array([runner.compare(a(*raw), b(*raw)) for _ in range(6)])
  assert np.isfinite(result).all() and np.any(result > 0)
"""], check=True, timeout=180)


@pytest.mark.skipif(not os.getenv('ETCW_WARP_DIR'), reason='requires both original big driving warp artifacts')
@pytest.mark.parametrize('size', SENSORS)
def test_stock_warp_reference(size, monkeypatch):
  from openpilot.common import sunny_models
  from openpilot.sunnypilot.modeld_v2 import foveation
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts

  name = f'big_driving_warp_{size[0]}x{size[1]}_tinygrad.pkl'
  path = Path(os.environ['ETCW_WARP_DIR']) / name
  assert (sunny_models.digest(path), path.stat().st_size) == sunny_models.WARPS[name]
  header, blob = read_parts(str(path))[0]['run']

  def read(spec):
    return np.frombuffer(blob[slice(*spec['data'])], spec['dtype']).reshape(spec['shape'])

  check = header['check']
  inputs = {k[0]: read(spec) for k, spec, _ in check['inputs']}
  # Synthetic projective matrices can have a negative denominator everywhere.
  # A global sign change preserves every ray without weakening calibration checks.
  matrices = inputs['M_inv']
  matrices = matrices * np.sign(matrices[:, 2:3, 2:3])
  monkeypatch.setattr(foveation, 'get_warp_matrix', lambda rpy, intrinsic, wide: matrices[int(wide)])
  warp = CameraWarp(size, [0.]*3, padded=True, expanded=False)
  assert inputs['input_frame'].shape == (2, warp.length)
  np.testing.assert_array_equal(warp(*inputs['input_frame']), read(check['outputs'][0]))
