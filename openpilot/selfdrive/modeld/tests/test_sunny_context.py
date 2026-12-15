import os
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.common import sunny_models as catalog
from openpilot.selfdrive.modeld.sunny_context import speed_input
from openpilot.selfdrive.modeld.tests.test_tw_runtime import transforms
from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS, grid
from openpilot.sunnypilot.modeld_v2.tw_view import CameraSampler, dual_view

NOW = 10_000_000_000


class Services(dict):
  def __init__(self):
    super().__init__(navInstructionCarrot=NS(speedLimit=25., carrotSourceMonoTime=NOW),
                     navInstruction=NS(speedLimit=20.),
                     liveTracks=NS(errors=NS(to_dict=dict), points=[
                       NS(dRel=10., yRel=-2., vRel=3., aRel=float('nan'))]))
    self.valid = dict.fromkeys(self, True)
    self.alive = dict.fromkeys(self, True)
    self.logMonoTime = dict.fromkeys(self, NOW)


def test_limit_sources_and_expiry():
  sm = Services()
  assert speed_input(sm, NOW, 1, vision_only=True).item() == 25.
  sm['navInstructionCarrot'].carrotSourceMonoTime -= 1_500_000_001
  assert speed_input(sm, NOW, 1, vision_only=True).item() == 20.
  for value in (np.nan, np.inf, 0, 45., -1):
    sm['navInstruction'].speedLimit = value
    assert not speed_input(sm, NOW, 1, vision_only=True).any()
  sm['navInstruction'].speedLimit = 10.
  assert not speed_input(sm, NOW + 1_500_000_001, 1, vision_only=True).any()
  assert not speed_input(sm, NOW - 1, 1, vision_only=True).any()
  sm.valid['navInstruction'] = False
  assert not speed_input(sm, NOW, 1, vision_only=True).any()


def test_context_radar_never_crosses_vision_only_or_stale():
  sm = Services()
  x = speed_input(sm, NOW, 162, vision_only=False)
  np.testing.assert_allclose(x[:7], [25/30, 1, .1, -.2, .1, 0, 1])
  assert not x[7:].any()
  assert not speed_input(sm, NOW, 162, vision_only=True)[2:].any()
  assert not speed_input(sm, NOW + 150_000_001, 162, vision_only=False)[2:].any()
  sm['liveTracks'].errors.to_dict = lambda: {'canError': True}
  assert not speed_input(sm, NOW, 162, vision_only=False)[2:].any()


@pytest.mark.parametrize('size', SENSORS)
def test_foveated_dual_and_light(size):
  rpy = [.003, -.01, .01]
  tf = transforms(size, rpy)
  rng = np.random.default_rng(543)
  for view in ('dual', 'foveated', 'stock'):
    sampler = CameraSampler(*size, view=view, light=view == 'stock')
    frames = {k: rng.integers(0, 256, sampler.length, np.uint8) for k in tf}
    result = sampler.sample(frames, tf)
    reference = CameraWarp(size, rpy, padded=True, expanded=view == 'foveated', periphery=dual_view if view == 'dual' else None)
    np.testing.assert_array_equal(np.stack([result['img'],result['big_img']]), reference(*frames.values()))
    if view == 'stock':
      assert result['light_img'].shape == (1, 6, 128, 256)
      assert not np.array_equal(result['light_img'][0], result['img'])
      frames['img'][:] = 123
      assert np.all(sampler.sample(frames, tf)['light_img'] == 123)
    if view == 'dual':
      stock = CameraWarp(size, rpy, padded=True, expanded=False)
      for actual, original in zip(sampler.maps, stock.indices, strict=True):
        assert not np.array_equal(actual, original)
        np.testing.assert_array_equal(actual[:,16:88,64:192], original[:,16:88,64:192])
    for wide in (False, True):
      x, y = grid(size[0], wide, compact=True)
      assert x.shape == y.shape == (256, 512)
      assert np.all(np.diff(x,axis=1) > 0) and np.all(np.diff(y,axis=0) > 0)


@pytest.mark.parametrize('model_id', [910, 935])
@pytest.mark.skipif(not os.getenv('SPEED_MODELS'), reason='requires verified QCOM artifacts')
def test_speed_graph_and_parser(model_id):
  from openpilot.sunnypilot.modeld_v2.frame_fusion import frame_part
  from openpilot.sunnypilot.modeld_v2.helpers import read_parts
  from openpilot.sunnypilot.modeld_v2.model_adapters import NativeTinygradAdapter
  from openpilot.sunnypilot.modeld_v2.tw_runtime import FullViewInference
  from tinygrad import Tensor

  path = Path(os.environ['SPEED_MODELS']) / f'{model_id}.pkl'
  entry, = [v for k,v in catalog.catalog().items() if k.startswith(f'sunny-limit-{model_id}-')]
  assert catalog.digest(path) == entry['sha256']
  parts, extras = read_parts(str(path))
  header, blob = frame_part(None, parts, extras)['run']
  sample = blob[slice(*header['check']['inputs'][0][1]['data'])]
  raw, data = parts['run']
  orig = {key[0]: data[slice(*spec['data'])] for key, spec, _ in raw['check']['inputs']}
  for group in ('input_specs', 'output_specs'):
    extras[group] = {k: (shape,dtype,'CPU') for k,(shape,dtype,_) in extras[group].items()}

  # Validate input layout and parser against reference outputs without executing QCOM binaries.
  class Reference:
    input_names = ['host']

    def __call__(self, host, output_buffers, **states):
      assert host.numel() == len(sample)
      for out, spec in zip(output_buffers.values(), header['check']['outputs'], strict=True):
        array = np.frombuffer(blob[slice(*spec['data'])],dtype=spec['dtype']).reshape(spec['shape']).copy()
        out.assign(Tensor(array, device='CPU')).realize()

  size = (1344, 760)
  adapter = NativeTinygradAdapter({**extras, 'run': Reference()}, *size, 'CPU', 'CPU', 'CPU', sampled_frame_size=196608)
  assert len(sample) == adapter.packed_input.size
  adapter.packed_input[:] = np.frombuffer(sample, dtype=np.uint8)
  for name in ('action_t', 'light_img', 'speed_limit', 'traffic_convention'):
    assert adapter.numpy_inputs[name].tobytes() == orig[name]
    slot = next(x['slot'] for x in raw['inputs'] if x['name'] == name)
    bound = [mapped for source, merged in zip(raw['calls'], header['calls'][1:], strict=True)
             for arg, mapped in zip(source['args'], merged['args'], strict=True) if arg.get('input') == slot]
    offset = adapter.numpy_inputs[name].ctypes.data - adapter.packed_input.ctypes.data
    assert bound and all(b['offset'] == offset and b['nbytes'] == len(orig[name]) for b in bound)
  assert adapter.frames.tobytes() == orig['new_img']
  sampler = CameraSampler(*size, view='stock', light=True)
  engine = FullViewInference(adapter, entry, sampler)
  tf = transforms(size, [0.,0.,0.])
  frames = {k: np.full(sampler.length, 51, np.uint8) for k in tf}
  context = speed_input(Services(), NOW, entry['speed_width'], vision_only=False)
  inputs = {'desire_pulse': np.zeros(8)}
  engine.run(frames, tf, dict(inputs, speed_limit=context))
  np.testing.assert_array_equal(adapter.numpy_inputs['speed_limit'].ravel(), context)
  assert (adapter.numpy_inputs['light_img'] == 51).all()
  engine.run(frames, tf, inputs)
  assert not adapter.numpy_inputs['speed_limit'].any()
