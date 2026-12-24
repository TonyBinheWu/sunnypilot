import cv2
import numpy as np
import pytest

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.sunnypilot.modeld_v2.tw_view import CameraSampler
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from tools.dual_track import compare_upload as c


def model_warp(frame, matrix, stride, rows):
  """compile_modeld's warp, op for op."""
  def pick(m, w, h, source_w, source_h):
    x, y = np.arange(w, dtype=np.float32)[None], np.arange(h, dtype=np.float32)[:, None]
    a, b, z = (row[0]*x + row[1]*y + row[2] for row in m)
    return np.clip(np.rint(b/z), 0, source_h-1).astype(int), np.clip(np.rint(a/z), 0, source_w-1).astype(int)
  v, u = pick(matrix, 512, 256, c.W, c.H)
  luma = frame[v*stride + u]
  v, u = pick(matrix * np.array([[1, 1, .5], [1, 1, .5], [2, 2, 1]], np.float32), 256, 128, c.W//2, c.H//2)
  chroma = stride*(rows + v) + 2*u
  return np.stack([luma[0::2, 0::2], luma[1::2, 0::2], luma[0::2, 1::2], luma[1::2, 1::2], frame[chroma], frame[chroma+1]])


@pytest.mark.parametrize('rpy', [(0, 0, 0), (0, -.029, -.031), (.01, .06, .05), (-.01, -.08, .02)])
def test_shrinking_on_the_device_takes_the_same_pixels(rpy):
  stride, rows, _, size = get_nv12_info(c.W, c.H)
  random = np.random.default_rng(3)
  frames = {k: random.integers(0, 256, size, dtype=np.uint8) for k in ('img', 'big_img')}
  cameras = DEVICE_CAMERAS[('mici', 'os04c10')]
  rpy = np.array(rpy, np.float32)
  transforms = {'img': get_warp_matrix(rpy, cameras.fcam.intrinsics, False).astype(np.float32),
                'big_img': get_warp_matrix(rpy, cameras.ecam.intrinsics, True).astype(np.float32)}
  images = CameraSampler(c.W, c.H, view='stock').sample(frames, transforms)
  for key, frame in frames.items():
    np.testing.assert_array_equal(images[key], model_warp(frame, transforms[key], stride, rows))


def test_picture_layout():
  stride, rows, uv_rows, _ = get_nv12_info(c.W, c.H)
  picture = np.random.default_rng(1).integers(0, 256, (c.H, c.W, 3), dtype=np.uint8)
  out = c.nv12(picture, stride, rows, stride*(rows + uv_rows))
  i420 = cv2.cvtColor(picture, cv2.COLOR_BGR2YUV_I420).reshape(-1)
  assert np.array_equal(out[:c.W], i420[:c.W]) and not out[c.W:stride].any()
  assert out[stride*rows] == i420[c.W*c.H] and out[stride*rows + 1] == i420[c.W*c.H*5//4]


def test_report_sets_the_change_against_the_model_s_own_variation(tmp_path):
  base = np.linspace(0, 1, 40).reshape(20, 1, 2)
  for mode, shift in (('whole', 0.), ('again', .001), ('shrunk', .01)):
    np.savez(tmp_path / f'{mode}.npz', times=np.full(20, 42. if mode != 'shrunk' else 34.), sampling=np.zeros(20), loaded=1., out_action=base + shift)
  result = c.report(tmp_path)
  assert result['outputs']['action']['by_itself']['max'] == pytest.approx(.001)
  assert result['outputs']['action']['shrunk']['max'] == pytest.approx(.01)
  assert result['timing']['whole']['over_35_ms'] == 20 and result['timing']['shrunk']['over_35_ms'] == 0


def test_refuses_to_run_when_not_parked(monkeypatch, tmp_path):
  monkeypatch.setattr(c, 'parked', lambda wait=False: False)
  monkeypatch.setattr('sys.argv', ['compare_upload', str(tmp_path)])
  with pytest.raises(SystemExit, match='Park first'):
    c.main()
  with pytest.raises(RuntimeError, match='Park first'):
    c.child('whole', tmp_path)
