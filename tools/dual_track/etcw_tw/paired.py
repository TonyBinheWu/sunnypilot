"""Offline A/B runners for the same frozen ETCW checkpoint. No publishers."""
import hashlib
from pathlib import Path
import sys

import numpy as np

from openpilot.common import sunny_models
from openpilot.sunnypilot.modeld_v2.foveation import _chestnut, _offroad
from .decoder import decode, verify_base


class Paired:
  metrics = ('lateral_accel', 'longitudinal_accel', 'plan_y_mean', 'lead_probability_mean')

  def compare(self, stock, tw):
    a, b = self.step(0, stock), self.step(1, tw)
    diff = np.abs(a['action'] - b['action'])[0]
    return (float(diff[0]), float(diff[1]), float(np.abs(a['plan'][0, :, 1]-b['plan'][0, :, 1]).mean()),
            float(np.abs(a['lead_prob']-b['lead_prob']).mean()))

  def set_long_time(self, seconds):
    # Keep lateral timing, desire and traffic convention identical to the baseline experiment.
    if not np.isfinite(seconds) or seconds <= 0:
      raise ValueError('invalid longitudinal horizon')
    action = self.fixed_inputs()['action_t']
    action[0, 1] = seconds
    self.fixed['action_t'] = self.upload(action) if isinstance(self, PairedETCW) else action

  @staticmethod
  def fixed_inputs():
    # Same non-image conditions on both branches, without a maneuver request.
    return {k: np.array(v, np.float32) for k, v in (
      ('action_t', [[.3, .3]]), ('desire', [0.]*8), ('traffic_convention', [[1., 0.]]))}


class PairedETCW(Paired):
  backend = 'gfx1200'

  def __init__(self, path):
    _offroad()
    verify_base(path)
    runtime = sunny_models.runtime().resolve()
    if 'tinygrad' in sys.modules or not (runtime/'tinygrad/__init__.py').is_file():
      raise RuntimeError('start a fresh process with the installed ETCW runtime')
    sys.path.insert(0, str(runtime))
    self.guard = _chestnut(etcw=True)
    import tinygrad
    if not Path(tinygrad.__file__).resolve().is_relative_to(runtime):
      raise RuntimeError('incorrect tinygrad runtime')
    self.tensor = tinygrad.Tensor
    self.device = tinygrad.Device['AMD']
    from openpilot.sunnypilot.modeld_v2.helpers import load_model, patch_fetch_fw
    patch_fetch_fw()
    self.check()
    model = load_model(str(path), verify=True)
    self.run = model['run']
    self.check()
    self.inputs, self.outputs = model['input_specs'], model['output_specs']
    # The compiled graph binds output_buffers by insertion order.
    if tuple(self.outputs) != ('outputs', 'next_state_img_q', 'next_state_desire_q', 'next_state_feat_q'):
      raise ValueError('unexpected ETCW output slots')
    self.fixed = {k: self.upload(v) for k, v in self.fixed_inputs().items()}
    self.history = []

  def upload(self, array):
    return self.tensor(array, device='AMD').realize()

  def check(self):
    _offroad()
    self.guard.check()
    if self.device.error_state.host.view(fmt='q')[0]:
      raise RuntimeError('AMD device fault during replay')

  def reset(self, branches=2):
    self.check()
    self.history.clear()
    for _ in range(branches):
      # Separate read/write buffers, swapped only after a successful synchronous readback.
      self.history.append([{k: self.upload(np.zeros(shape, dtype=dtype)) for k, (shape, dtype, _) in self.outputs.items()}
                           for _ in range(2)])

  def step(self, lane, image):
    self.check()
    shape, dtype, _ = self.inputs['new_img']
    if image.shape != shape or image.dtype != np.dtype(dtype) or not image.flags.c_contiguous:
      raise ValueError('invalid ETCW input')
    previous, output = self.history[lane]
    states = {name.removeprefix('next_'): buf for name, buf in previous.items() if name.startswith('next_')}
    self.run(**self.fixed, **states, new_img=self.upload(image), output_buffers=output)
    result = decode(output['outputs'].numpy())
    self.check()
    self.history[lane].reverse()
    return result


class PairedONNX(Paired):
  """Desktop replay. Pin the corresponding upstream ONNX export, never substitute another checkpoint."""
  backend = 'ONNXRuntime-CUDA'
  sha256 = '613f7910e59f3053c98a8656da8fe65b0a82d203f744e9926f2033b31c662d4a'

  def __init__(self, model, onnx):
    from openpilot.common.device_inference import PHYSICAL
    if PHYSICAL:
      raise RuntimeError('ONNX comparison is desktop only')
    verify_base(model)
    with onnx.open('rb') as file:
      if hashlib.file_digest(file, 'sha256').hexdigest() != self.sha256:
        raise ValueError('incorrect ETCW ONNX export')
    import onnxruntime as ort
    from openpilot.sunnypilot.modeld_v2.helpers import read_parts
    _, extras = read_parts(str(model))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 2
    opts.inter_op_num_threads = 1
    opts.log_severity_level = 3
    self.session = ort.InferenceSession(str(onnx), sess_options=opts, providers=['CUDAExecutionProvider'])
    self.session.disable_fallback()
    if self.session.get_providers()[0] != 'CUDAExecutionProvider':
      raise RuntimeError('ONNX Runtime CUDA unavailable')
    meta = self.session.get_modelmeta().custom_metadata_map
    if any(meta.get(k) != extras['metadata']['metadata'][k] for k in ('model_checkpoint', 'output_slices')):
      raise ValueError('ETCW checkpoint or outputs differ')
    for specs, nodes in [(extras['input_specs'], self.session.get_inputs()), (extras['output_specs'], self.session.get_outputs())]:
      if {k: tuple(shape) for k, (shape, _, _) in specs.items()} != {n.name: tuple(n.shape) for n in nodes}:
        raise ValueError('ETCW tensor layout mismatch')
    self.states = {k: (shape, dt) for k, (shape, dt, _) in extras['input_specs'].items() if k.startswith('state_')}
    self.fixed = self.fixed_inputs()
    self.names = ['outputs', *('next_'+k for k in self.states)]

  def reset(self, branches=2):
    self.history = [{k: np.zeros(shape, dt) for k, (shape, dt) in self.states.items()} for _ in range(branches)]

  def step(self, lane, image):
    packet, *states = self.session.run(self.names, self.fixed | self.history[lane] | {'new_img': image})
    self.history[lane] = dict(zip(self.states, states, strict=True))
    return decode(packet)


class SceneONNX(PairedONNX):
  """Keep the large image/feature queues on the GPU across consecutive scene frames."""
  def reset(self, branches=2):
    from onnxruntime import OrtValue
    self.history = [{k: OrtValue.ortvalue_from_numpy(np.zeros(shape, dt), 'cuda', 0)
                     for k, (shape, dt) in self.states.items()} for _ in range(branches)]

  def step(self, lane, image):
    io = self.session.io_binding()
    io.bind_cpu_input('new_img', image)
    for name, value in self.fixed.items():
      io.bind_cpu_input(name, value)
    for name, value in self.history[lane].items():
      io.bind_ortvalue_input(name, value)
    io.bind_output('outputs', 'cpu')
    for name in self.names[1:]:
      io.bind_output(name, 'cuda', 0)
    self.session.run_with_iobinding(io)
    packet, *states = io.get_outputs()
    self.history[lane] = dict(zip(self.states, states, strict=True))
    return decode(packet.numpy())
