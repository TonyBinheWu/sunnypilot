"""Opt-in ETCW Full View TW. Keep the original model and recurrent state layout."""
from functools import partial
import time

import numpy as np

from openpilot.common.transformations.camera import DEVICE_CAMERAS
from openpilot.common.transformations.model import get_warp_matrix
from openpilot.sunnypilot.modeld_v2.foveation import SENSORS
from openpilot.sunnypilot.modeld_v2.inference import Inference
from openpilot.sunnypilot.modeld_v2.tw_view import IMAGE_BYTES, IMAGE_SHAPE, SideSampler


def create_engine(model, entry, width, height, device):
  from openpilot.sunnypilot.modeld_v2.frame_fusion import frame_part
  from openpilot.sunnypilot.modeld_v2.helpers import load_model
  from openpilot.sunnypilot.modeld_v2.model_adapters import NativeTinygradAdapter

  usb = device.is_usb() if callable(device.is_usb) else device.is_usb
  if not usb or device.arch != 'gfx1200' or not entry['big']:
    raise ValueError('Full View TW requires USB AMD gfx1200')
  sampler = SideSampler(width, height)
  jits = load_model(str(model), verify=True, extend=partial(frame_part, None))
  if (jits['input_specs']['new_img'] != (IMAGE_SHAPE, 'uint8', 'AMD') or
      tuple(jits['output_specs']) != ('outputs', 'next_state_img_q', 'next_state_desire_q', 'next_state_feat_q')):
    raise ValueError('incompatible ETCW graph')
  adapter = NativeTinygradAdapter(jits, width, height, 'AMD', 'AMD', 'AMD', chestnut=True,
                                  sampled_frame_size=IMAGE_BYTES // 2)
  return FullViewInference(adapter, entry, sampler)


class FullViewInference(Inference):
  def __init__(self, adapter, entry, sampler):
    super().__init__(adapter, entry)
    self.sampler = sampler

  def run(self, frames, transforms, inputs):
    images = self.sampler.sample(frames, transforms)
    result = super().run(images, transforms, inputs)
    if 'action' not in result or result['action'].shape != (1, 2):
      raise ValueError('invalid ETCW action')
    return result

  def check_cadence(self, frames, device):
    # Run after worker warmup and before reset/ready. This is a throughput check,
    # not a substitute for route replay, thermal soak or closed-course validation.
    dc = DEVICE_CAMERAS[SENSORS[self.sampler.size]]
    transforms = {name: get_warp_matrix(np.zeros(3), camera.intrinsics, wide).astype(np.float32)
                  for name, camera, wide in (('img', dc.fcam, False), ('big_img', dc.ecam, True))}
    inputs = {'desire_pulse': np.zeros(8), 'traffic_convention': np.array([1., 0.]), 'action_t': np.array([.3, .875])}
    self.run(frames, transforms, inputs)
    durations = []
    for _ in range(20):
      start = time.monotonic()
      self.run(frames, transforms, inputs)
      if device.error_state.host.view(fmt='q')[0]:
        raise RuntimeError('Full View TW eGPU fault')
      durations.append(time.monotonic() - start)
    if sum(durations) > len(durations) * .05 or max(durations) >= .15:
      raise RuntimeError('Full View TW failed 20 Hz eGPU startup check')
