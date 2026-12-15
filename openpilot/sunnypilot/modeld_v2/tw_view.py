"""ETCW dual camera sampling. Consume modeld's calibrated matrices including any camera trim."""
import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import PROFILES, SENSORS, projection_indices
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

IMAGE_SHAPE = (2, 6, 128, 256)
IMAGE_BYTES = 2 * 6 * 128 * 256

# Preserve the stock pixels around the horizon. Slices index packed 2x2 cells.
CENTER = (slice(16, 88), slice(64, 192))


def periphery(size, wide, sx, sy, *, fraction=1.):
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
  return (spread(sx, w, 2*x.start, 2*x.stop-1, left-256, left-255),
          spread(sy.T, h, 2*y.start, 2*y.stop-1, top-cy, bottom-(255-cy)).T)


def side_view(size, wide, sx, sy):
  """Leave all telephoto and vertical geometry unchanged. Expand only peripheral wide columns."""
  if not wide:
    return sx, sy
  x, _ = periphery(size, wide, sx, sy, fraction=.25)
  return x, sy


class SideSampler:
  """Cache only the current pair of transforms. Never reuse a frame or a failed projection."""
  def __init__(self, width, height):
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
        indices, clipped = projection_indices(self.size, bool(i), matrix, True, False, side_view)
        if clipped >= 1. or np.linalg.det(matrix.astype(np.float64)) <= 0:
          raise ValueError('invalid Full View TW projection')
        self.maps[i], self.keys[i] = indices, key
      images[name] = raw[self.maps[i]]
    return images
