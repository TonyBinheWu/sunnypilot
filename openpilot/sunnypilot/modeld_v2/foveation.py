"""Dual-camera projection and replay helpers. No camera subscriptions or control outputs.

Geometry adapted from sunnypilot/sunnypilot #2144 (64ad29ff), copyright
2021- sunnypilot and contributors. See LICENSE.md.
"""
import math
import os
from functools import lru_cache

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

SHAPE = (2, 6, 176, 256)
SENSORS = {(1344, 760): ('mici', 'os04c10'), (1928, 1208): ('tizi', 'ox03c10')}
# Horizontal half-angle, elevation above/below horizon, cross-axis coupling.
PROFILES = {
  1344: ((29, 16, 16, .75), (54, 36, 34, .75)),
  1928: ((18, 12, 12, 0.), (54, 36, 34, .5)),
}


@lru_cache(maxsize=8)
def grid(width, wide, expanded=True, *, compact=False):
  if not expanded:
    y, x = np.indices((256, 512), dtype=np.float32)
    return x, y
  side, up, down, coupling = PROFILES[width][wide]
  focal, center = (455., 151.8) if wide else (910., 47.6)

  def growth(angle, distance):
    return (math.tan(math.radians(angle)) * focal / distance - 1.) * (256 / distance)**2

  lo, hi = 1., 350.
  for _ in range(60):
    horizon = (lo + hi) / 2
    if growth(up, horizon) > growth(down, 351 - horizon):
      lo = horizon
    else:
      hi = horizon
  y, x = np.ogrid[:352, :512]
  u, v = x - 256., y - horizon
  if compact:
    # ETCW has 256 rows. Map both ends of the 352-row virtual canvas onto it
    # without moving the horizon or changing its local vertical scale.
    v = np.arange(256, dtype=np.float64)[:, None] - center
    v = v + np.where(v < 0., (center - horizon) * (v / center)**2,
                     (351 - horizon - (255 - center)) * (v / (255 - center))**2)
  dx, dy = (u / 256)**2, (v / 256)**2
  gx = 256 + u * (1 + growth(side, 256) * (dx + coupling * dy))
  gy = center + v * (1 + growth(up, horizon) * (dy + coupling * dx))
  return gx.astype(np.float32), gy.astype(np.float32)


@lru_cache(maxsize=4)
def etcw_grid(width, wide):
  """Blend PR 2144 rays only outside ETCW's trained central window.

  Keep the horizon and central 256x144 exactly stock. The compact map is
  evaluated once, not resized from a sampled NV12 image. Limit displacement
  to 1/8 road and 1/4 wide of the full change, with smooth edge transitions.
  """
  x, y = grid(width, wide, False)
  fx, fy = grid(width, wide, compact=True)
  def feather(value):
    t = np.clip(value, 0., 1.)
    return t*t*(3.-2.*t)
  dx = feather((np.abs(x-255.5)-127.5)/128.)
  dy = feather(np.maximum((32.-y)/32., (y-175.)/80.))
  strength = .25 if wide else .125
  return x + strength*dx*(fx-x), y + strength*dy*(fy-y)


def _indices(size, wide, rpy, padded, expanded, periphery, compact=False, etcw2144=False):
  dc = DEVICE_CAMERAS[SENSORS[size]]
  camera = dc.ecam if wide else dc.fcam
  matrix = get_warp_matrix(rpy, camera.intrinsics, wide).astype(np.float32)
  return projection_indices(size, wide, matrix, padded, expanded, periphery, compact=compact, etcw2144=etcw2144)


def projection_indices(size, wide, matrix, padded, expanded, periphery, *, compact=False, etcw2144=False):
  w, h = size
  if etcw2144 and (expanded or compact or periphery is not None):
    raise ValueError('conflicting camera profiles')
  x, y = etcw_grid(w, wide) if etcw2144 else grid(w, wide, expanded, compact=compact)
  if not expanded and not etcw2144:
    # Separable stock rays: multiply one row and one column, then broadcast.
    x, y = x[:1], y[:, :1]
  a, b, z = (row[0]*x + row[1]*y + row[2] for row in matrix)
  if not np.isfinite(matrix).all() or np.any(z <= 0):
    raise ValueError("invalid calibration projection")
  sx, sy = np.divide(a, z, out=a), np.divide(b, z, out=b)
  if not np.isfinite(sx).all() or not np.isfinite(sy).all():
    raise ValueError("nonfinite camera projection")
  if periphery is not None:
    sx, sy = periphery(size, wide, sx, sy)
  clipped = np.mean((sx < 0) | (sx > w-1) | (sy < 0) | (sy > h-1))
  stride, rows = get_nv12_info(w, h)[:2] if padded else (w, h)

  def index(values, length):
    return np.clip(np.rint(values), 0, length - 1).astype(np.int32)

  luma = index(sy, h)
  luma *= stride
  luma += index(sx, w)
  uv = (rows + index(sy[::2, ::2]/2, h//2))*stride + 2*index(sx[::2, ::2]/2, w//2)
  # Match the model's four Y planes (00, 10, 01, 11), then interleaved NV12 U/V.
  planes = [luma[j::2, i::2] for i in range(2) for j in range(2)]
  return np.stack([*planes, uv, uv+1]), float(clipped)


def _gather(out, source, lookup):
  from tinygrad import UOp
  from tinygrad.uop.ops import KernelInfo
  i = UOp.range(out.numel(), 0)
  return out[i].store(source[lookup[i].cast(i.dtype)]).end(i).sink(arg=KernelInfo(name="dual_view_gather"))


def _offroad():
  from openpilot.common.device_inference import PHYSICAL
  if PHYSICAL:
    from openpilot.common.params import Params
    params = Params()
    if not params.get_bool('IsOffroad') or params.get_bool('IsOnroad') or params.get_bool('IsEngaged'):
      raise RuntimeError("offline replay requires an idle device")


@lru_cache(maxsize=1)
def _chestnut(*, etcw=False):
  # Use the same ownership and power guard as the dedicated replay worker.
  from openpilot.common import device_inference
  from openpilot.selfdrive.modeld.egpu_power_guard import attach, configure_etcw_load, configure_guarded_load
  from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
  claim_gpu_owner()
  if etcw and device_inference.C4:
    cap, supply = configure_etcw_load()
  else:
    cap, supply = configure_guarded_load(), None
  os.environ.update(DEV='USB+AMD:LLVM', GMMU='0', JIT_BATCH_SIZE='0')
  from tinygrad import Device
  gpu = Device['AMD']
  usb = gpu.is_usb() if callable(gpu.is_usb) else gpu.is_usb
  if not usb or gpu.arch != "gfx1200":
    raise ValueError("Chestnut USB gfx1200 required")
  return attach(gpu, cap, expected_direct=supply)


class CameraWarp:
  """Build the lookup once per calibration. Works with padded VisionIPC or tight replay NV12."""
  def __init__(self, size, rpy, *, padded=False, expanded=True, device="NP", periphery=None, compact=False, etcw2144=False):
    if compact and not expanded:
      raise ValueError("compact mapping requires an expanded grid")
    if expanded and periphery is not None:
      raise ValueError("peripheral remapping requires the original grid")
    size = tuple(size)
    if size not in SENSORS:
      raise ValueError("unsupported sensor geometry")
    w, h = size
    rpy = np.asarray(rpy, dtype=np.float32)
    if rpy.shape != (3,) or not np.isfinite(rpy).all():
      raise ValueError("invalid calibration")
    stride, rows, uv_rows, _ = get_nv12_info(w, h)
    self.length = stride * (rows + uv_rows) if padded else w*h*3//2
    indices, self.clipped = zip(*(_indices(size, wide, rpy, padded, expanded, periphery, compact, etcw2144) for wide in (False, True)), strict=True)
    self.shape = (2, *indices[0].shape)
    self.indices = indices
    self.padded = padded
    self.device = device
    if device != "NP":
      if device not in ("AMD", "QCOM", "CUDA", "CPU"):
        raise ValueError("unsupported replay backend")
      self._check_device()
      from tinygrad import Tensor
      self.maps = [Tensor(idx.flatten(), device=device).realize() for idx in indices]

  def _check_device(self):
    if self.device in ('QCOM', 'AMD'):
      _offroad()
    if self.device == 'AMD':
      _chestnut().check()

  def __call__(self, road, wide):
    frames = (road, wide)
    if any(f.dtype != np.uint8 or f.ndim != 1 or f.size < self.length or
           (not self.padded and f.size != self.length) or not f.flags.c_contiguous for f in frames):
      raise ValueError("expected two complete contiguous NV12 buffers")
    if self.device == "NP":
      return np.stack([f[idx] for f, idx in zip(frames, self.indices, strict=True)])
    self._check_device()
    from tinygrad import Tensor
    planes = []
    for frame, lookup in zip(frames, self.maps, strict=True):
      data = frame[:self.length]
      source = Tensor(data if data.flags.writeable else data.copy(), device=self.device).realize()
      out = Tensor.empty(lookup.numel(), device=self.device, dtype="uint8")
      planes.append(out.custom_kernel(source, lookup, fxn=_gather)[0])
    output = Tensor.stack(*planes).reshape(self.shape).numpy()
    self._check_device()
    return output


def road_context(limit_ms, points, width=162):
  """PR #2144 speed_limit contract. Caller supplies only fresh, valid radar data."""
  if width not in (1, 162):
    raise ValueError("unknown speed_limit input")
  limit = limit_ms if 0 < limit_ms < 45 else 0.
  if width == 1:
    return np.array([limit], np.float32)
  out = np.zeros(162, np.float32)
  out[:2] = limit/30, bool(limit)
  valid = [p for p in points if 0 < p[0] < 150 and abs(p[1]) < 15 and math.isfinite(p[2])]
  for dest, (d, y, v, a) in zip(out[2:].reshape(32, 5), sorted(valid, key=lambda p: p[0]), strict=False):
    dest[:] = d/100, y/10, v/30, a if math.isfinite(a) else 0, 1
  return out


def replay_inputs(metadata, specs, images, *, fidx=3, limit_ms=0., points=()):
  """Build just the new inputs for an explicitly matching native model."""
  if metadata.get('view') != 'foveated' or images.shape != SHAPE or images.dtype != np.uint8 or 'new_img' not in specs:
    raise ValueError("foveated metadata and matching dual image required")
  if 'state_img_q' in specs and tuple(specs['state_img_q'][0][-3:]) != SHAPE[-3:]:
    raise ValueError("incompatible image history")
  inputs = {'new_img': images}
  for key in ('new_img', 'fidx', 'speed_limit'):
    if key != 'new_img' and key not in specs:
      continue
    shape, dtype, _ = specs[key]
    if key == 'new_img':
      if tuple(shape) != SHAPE or np.dtype(dtype) != np.uint8:
        raise ValueError("incompatible model image contract")
      continue
    if np.dtype(dtype) != np.float32 or any(dim < 1 for dim in shape):
      raise ValueError("expected float32 context")
    if key == 'fidx':
      if type(fidx) is not int or not 1 <= fidx <= 6 or math.prod(shape) != 1:
        raise ValueError("invalid FIDX")
      inputs[key] = np.full(shape, fidx, dtype=np.float32)
    else:
      inputs[key] = road_context(limit_ms, points, math.prod(shape)).reshape(shape)
  return inputs
