from types import SimpleNamespace

import av
import numpy as np
import pytest

from openpilot.selfdrive.alpamayo import camera_input


@pytest.mark.parametrize('camera', [1, 6])
def test_nv12_uses_one_swscale_thread_before_projection(monkeypatch, tmp_path, camera):
  nv12 = np.random.default_rng(7).integers(0, 256, (1140, 1344), dtype=np.uint8)
  from_ndarray = av.VideoFrame.from_ndarray
  expected = from_ndarray(nv12, format='nv12').to_ndarray(format='rgb24', threads=1)
  geometry, calibration = object(), object()
  calls = []

  def video_frame(array, *, format):
    frame = from_ndarray(array, format=format)
    def to_ndarray(**kwargs):
      calls.append(kwargs)
      return frame.to_ndarray(**kwargs)
    return SimpleNamespace(to_ndarray=to_ndarray)

  def project(array, view, lens, mount, *, cache_dir):
    assert (view, lens, mount, cache_dir) == (camera, geometry, calibration, tmp_path)
    assert array.flags.c_contiguous
    np.testing.assert_array_equal(array, expected)
    return array

  monkeypatch.setattr(av, 'VideoFrame', SimpleNamespace(from_ndarray=video_frame))
  monkeypatch.setattr(camera_input, 'project_rgb', project)
  for _ in range(2):
    camera_input.calibrated_image(nv12, camera, geometry, calibration, cache_dir=tmp_path)
  assert calls == [{'format': 'rgb24', 'threads': 1}] * 2


@pytest.mark.parametrize(('shape', 'dtype'), [((0, 8), np.uint8), ((9, 0), np.uint8), ((8, 8), np.uint8),
                                              ((9, 7), np.uint8), ((9, 8), np.uint16)])
def test_invalid_packed_nv12_is_rejected(shape, dtype, tmp_path):
  with pytest.raises(ValueError, match='NV12'):
    camera_input.calibrated_image(np.empty(shape, dtype=dtype), 6, {}, {}, cache_dir=tmp_path)


@pytest.mark.parametrize('shape', [(3, 64, 128), (64, 128, 3)])
def test_rgb_input_preserves_original_sampler(monkeypatch, shape, tmp_path):
  rgb = np.zeros(shape, dtype=np.uint8)
  monkeypatch.setattr(camera_input, 'project_rgb', lambda image, *args, **kwargs: image)
  assert camera_input.calibrated_image(rgb, 1, {}, {}, cache_dir=tmp_path) is rgb
