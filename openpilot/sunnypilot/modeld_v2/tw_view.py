"""ETCW dual camera sampling. Consume modeld's calibrated matrices including any camera trim."""
import ctypes
from functools import lru_cache
from pathlib import Path

import numpy as np

from openpilot.common.transformations.model import medmodel_intrinsics
from openpilot.sunnypilot.modeld_v2.foveation import PROFILES, SENSORS, projection_indices
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

IMAGE_SHAPE = (2, 6, 128, 256)
IMAGE_BYTES = 2 * 6 * 128 * 256

# Preserve the stock pixels around the horizon. Slices index packed 2x2 cells.
CENTER = (slice(16, 88), slice(64, 192))


def periphery(size, wide, sx, sy, *, fraction=1., horizontal_only=False):
  """Stretch only peripheral pixels. Do not extrapolate past a sensor edge."""
  if not 0 <= fraction <= 1:
    raise ValueError("invalid edge fraction")
  w, h = size
  side, up, down, _ = PROFILES[w][wide]
  fx, cy = (455., 151.8) if wide else (910., 47.6)
  # Limit both by the target field and by the calibrated margins in the actual frame.
  left, top, bottom = fx * np.tan(np.radians([side, up, down]))

  def spread(coord, length, lo, hi, before, after):
    n = coord.shape[1]
    axis = np.arange(n, dtype=np.float32)
    # Global offsets preserve monotonicity and do not bend lines along the other axis.
    scale = np.median(coord[:, -1] - coord[:, 0]) / (n-1)
    if scale <= 0 or not np.isfinite(coord).all():
      raise ValueError('invalid camera projection')
    start = fraction * min(max(0., before) * scale, max(0., coord[:, 0].min()-1))
    end = fraction * min(max(0., after) * scale, max(0., length-2-coord[:, -1].max()))
    return coord - start * np.maximum(0., (lo-axis)/lo)**2 + end * np.maximum(0., (axis-hi)/(n-1-hi))**2

  y, x = CENTER
  expanded = spread(sx, w, 2*x.start, 2*x.stop-1, left-256, left-255)
  if horizontal_only:
    return expanded, sy
  return expanded, spread(sy.T, h, 2*y.start, 2*y.stop-1, top-cy, bottom-(255-cy)).T


def side_view(size, wide, sx, sy):
  """Leave all telephoto and vertical geometry unchanged. Expand only peripheral wide columns."""
  if not wide:
    return sx, sy
  x, _ = periphery(size, wide, sx, sy, fraction=.25, horizontal_only=True)
  return x, sy


# PR #2144 light_frame.py, expressed relative to the calibrated road transform.
ROAD_FROM_LIGHT = medmodel_intrinsics @ np.linalg.inv([[1000., 0., 256.], [0., 1000., 200.], [0., 0., 1.]])


def dual_view(size, wide, sx, sy):
  # Preserve v1's wide input, the trained horizon and the road center. Ease
  # in extra horizontal coverage on the telephoto frame without stretching
  # its upper and lower corners as much as the middle of the image.
  if wide:
    return side_view(size, True, sx, sy)
  x, _ = periphery(size, False, sx, sy, fraction=.125, horizontal_only=True)
  return sx + (x - sx) * _road_feather(size[0]), sy


@lru_cache(maxsize=2)
def _road_feather(width):
  coupling = PROFILES[width][False][3]
  rows, cols = np.ogrid[-128:128, -256:256]
  # Restrict the extra road rays to the outer eighths. Keep the same
  # maximum displacement, tapering smoothly to zero at the inner edge.
  t = np.clip((np.abs(cols + .5) - 192.) / 64., 0., 1.)
  feather = np.where(t > 0., (2 * t / (1 + t))**2, 0.)
  return (feather * (1 - coupling * (rows / 128.)**2)).astype(np.float32)


STOCK_MAP = Path(__file__).parents[2] / 'selfdrive/modeld/libstock_map.so'


@lru_cache(maxsize=1)
def _native_map():
  try:
    function = ctypes.CDLL(str(STOCK_MAP)).stock_map
  except (OSError, AttributeError):
    return None  # not built: NumPy gives the same map, only slower
  function.argtypes = [ctypes.c_void_p] + [ctypes.c_int] * 4 + [ctypes.c_void_p]
  return function


def stock_indices(size, wide, matrix):
  """The map of the stock warp, and the share of its pixels outside the camera."""
  native = _native_map()
  if native is None:
    return projection_indices(size, wide, matrix, True, False, None)
  out = np.empty((6, 128, 256), np.int64)
  matrix = np.ascontiguousarray(matrix, np.float32)
  outside = native(matrix.ctypes.data, *size, *get_nv12_info(*size)[:2], out.ctypes.data)
  if outside < 0:
    raise ValueError('invalid calibration projection')
  return out, outside / (256 * 512)


class CameraSampler:
  """Cache only the current pair of transforms. Never reuse a frame or a failed projection."""
  def __init__(self, width, height, *, view='sides', light=False):
    if view not in ('sides', 'dual', 'etcw2144', 'foveated', 'stock'):
      raise ValueError('unknown camera view')
    self.view = view
    self.light = light
    self.light_map = None
    self.size = (width, height)
    if self.size not in SENSORS:
      raise ValueError('unknown Full View TW camera layout')
    stride, y, uv, _ = get_nv12_info(width, height)
    self.length = stride * (y + uv)
    self.maps = [None, None]
    self.keys = [None, None]

  def sample(self, frames, transforms):
    images = {}
    for i, name in enumerate(('img', 'big_img')):
      raw = frames[name]
      if raw.dtype != np.uint8 or raw.ndim != 1 or raw.size < self.length or not raw.flags.c_contiguous:
        raise ValueError('invalid Full View TW camera buffer')
      matrix = np.asarray(transforms[name], dtype=np.float32)
      if matrix.shape != (3, 3) or not np.isfinite(matrix).all():
        raise ValueError('invalid Full View TW transform')
      key = matrix.tobytes()
      if key != self.keys[i]:
        if self.view == 'stock':
          indices, clipped = stock_indices(self.size, bool(i), matrix)
        else:
          indices, clipped = projection_indices(self.size, bool(i), matrix, True, self.view == 'foveated',
                                                {'dual': dual_view, 'sides': side_view}.get(self.view),
                                                etcw2144=self.view == 'etcw2144')
        if clipped >= 1. or (self.view == 'etcw2144' and clipped > .1) or np.linalg.det(matrix.astype(np.float64)) <= 0:
          raise ValueError('invalid Full View TW projection')
        if self.light and not i:
          light_matrix = (matrix @ ROAD_FROM_LIGHT).astype(np.float32)
          light_map, clipped = projection_indices(self.size, False, light_matrix, True, False, None)
          if clipped >= 1.:
            raise ValueError('invalid light projection')
          self.light_map = light_map.astype(np.intp, copy=False)
        # Convert offsets only when calibration changes, not on every gather.
        self.maps[i], self.keys[i] = indices.astype(np.intp, copy=False), key
      images[name] = raw[self.maps[i]]
    if self.light:
      images['light_img'] = frames['img'][self.light_map][None]
    return images
