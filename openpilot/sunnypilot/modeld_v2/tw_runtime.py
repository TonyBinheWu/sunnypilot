"""Opt-in ETCW Full View TW. Keep the original model and recurrent state layout."""
from functools import partial
import time

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.sunnypilot.modeld_v2.foveation import SENSORS, SHAPE
from openpilot.sunnypilot.modeld_v2.inference import Inference
from openpilot.sunnypilot.modeld_v2.tw_view import IMAGE_SHAPE, CameraSampler


def startup_transforms(size):
  dc = DEVICE_CAMERAS[SENSORS[size]]
  return {name: get_warp_matrix(np.zeros(3), camera.intrinsics, wide).astype(np.float32)
          for name, camera, wide in (('img', dc.fcam, False), ('big_img', dc.ecam, True))}


def create_engine(model, entry, width, height, device):
  from openpilot.sunnypilot.modeld_v2.frame_fusion import frame_part
  from openpilot.sunnypilot.modeld_v2.helpers import load_model
  from openpilot.sunnypilot.modeld_v2.model_adapters import NativeTinygradAdapter

  big = entry['big']
  if big:
    usb = device.is_usb() if callable(device.is_usb) else device.is_usb
    if not usb or device.arch != 'gfx1200':
      raise ValueError('Full View TW requires USB AMD gfx1200')
  backend = 'AMD' if big else 'QCOM'
  jits = load_model(str(model), verify=True, extend=partial(frame_part, None))
  specs = jits['input_specs']
  native = jits['metadata']['metadata'].get('view') == 'foveated'
  view = entry['camera_view']
  shape, dtype, target = specs['new_img']
  if native != (view == 'foveated') or shape != (SHAPE if native else IMAGE_SHAPE) or np.dtype(dtype) != np.uint8 or target != backend:
    raise ValueError('incompatible camera profile')
  if 'state_img_q' in specs and specs['state_img_q'][0][-3:] != shape[-3:]:
    raise ValueError('incompatible camera history')
  if (big or view in ('sides', 'dual', 'etcw2144')) and tuple(jits['output_specs']) != ('outputs', 'next_state_img_q', 'next_state_desire_q', 'next_state_feat_q'):
    raise ValueError('incompatible ETCW graph')
  if 'fidx' in specs:
    dims, dtype, target = specs['fidx']
    if np.dtype(dtype) != np.float32 or target != backend or np.prod(dims) != 1:
      raise ValueError('incompatible fidx input')
  if 'speed_limit' in specs or entry.get('speed_width'):
    dims, dtype, target = specs['speed_limit']
    if np.dtype(dtype) != np.float32 or target != backend or np.prod(dims) not in (1, 162) or np.prod(dims) != entry['speed_width']:
      raise ValueError('incompatible speed input')
  sampler = CameraSampler(width, height, view=view, light='light_img' in specs)
  adapter = NativeTinygradAdapter(jits, width, height, backend, backend, backend, chestnut=big,
                                  sampled_frame_size=int(np.prod(shape)) // 2)
  return FullViewInference(adapter, entry, sampler)


class FullViewInference(Inference):
  def __init__(self, adapter, entry, sampler):
    super().__init__(adapter, entry)
    self.sampler = sampler
    self.sample_ms = 0.

  def run(self, frames, transforms, inputs):
    if self.guard is not None:
      self.guard.check()
    start = time.monotonic()
    images = self.sampler.sample(frames, transforms)
    self.sample_ms = (time.monotonic() - start) * 1000
    result = super().run(images, transforms, inputs)
    if 'action' not in result or result['action'].shape != (1, 2):
      raise ValueError('invalid sampled model action')
    return result

  def check_cadence(self, frames, device):
    # Run after worker warmup and before reset/ready. This is a throughput check,
    # not a substitute for route replay, thermal soak or closed-course validation.
    transforms = startup_transforms(self.sampler.size)
    inputs = {'desire_pulse': np.zeros(8), 'traffic_convention': np.array([1., 0.]), 'action_t': np.array([.3, .875])}
    self.run(frames, transforms, inputs)
    durations = []
    for _ in range(20):
      start = time.monotonic()
      self.run(frames, transforms, inputs)
      if device is not None and device.error_state.host.view(fmt='q')[0]:
        raise RuntimeError('Full View TW eGPU fault')
      durations.append(time.monotonic() - start)
    if sum(durations) > len(durations) * .05 or max(durations) >= .15:
      raise RuntimeError('Sampled model failed 20 Hz startup check')
