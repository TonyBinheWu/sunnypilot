"""Isolated 1.0 driving worker. Packed I/O adapted from commaai/openpilot 5df3948e (MIT)."""
from functools import partial
import os
from pathlib import Path
import pickle
import sys

import numpy as np

from openpilot.common import openpilot10_models as packages, sunny_models as library
from openpilot.selfdrive.modeld.output_validation import validate_compiled_output
from openpilot.selfdrive.modeld.parse_model_outputs import Parser
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info

# Both pinned checkpoints have the same driving heads, followed by a device-specific feature vector.
HEADS = dict(lane_lines=528, lane_lines_prob=8, road_edges=264, meta=55, desire_pred=32, pose=12,
             wide_from_device_euler=6, road_transform=12, plan=990, lead=144, lead_prob=3, desire_state=8, action=4)


def check_specs(jit, warp, big, frame_size):
  dev, features = ('AMD', 16384) if big else ('QCOM', 512)
  state = {'state_img_q': ((2, 5, 6, 128, 256), 'uint8', dev), 'state_desire_q': ((132, 1, 8), 'float32', dev),
           'state_feat_q': ((128, 1, features), 'float32', dev)}
  inputs = dict(state, new_img=((2, 6, 128, 256), 'uint8', dev), desire=((8,), 'float32', dev),
                traffic_convention=((1, 2), 'float32', dev), action_t=((1, 2), 'float32', dev))
  outputs = {'next_'+k: v for k, v in state.items()}
  outputs['outputs'] = ((1, sum(HEADS.values())+features+2), 'float32', dev)
  if (jit['input_specs'] != inputs or jit['output_specs'] != outputs or
      warp['input_specs'] != {'input_frame': ((2, frame_size), '|u1', dev), 'M_inv': ((2, 3, 3), '<f4', dev)}):
    raise ValueError('Incompatible openpilot 1.0 model or frame layout')
  return state, outputs['outputs'][0][-1]


def decode(parser, raw, count):
  if raw.shape != (1, count) or raw.dtype != np.float32:
    raise ValueError('Unexpected driving output layout')
  validate_compiled_output(raw, count)
  start, heads = 0, {}
  for name, width in HEADS.items():
    heads[name] = raw[:, start:start+width]
    start += width
  result = parser.parse_outputs(heads)
  if not all(np.isfinite(v).all() for v in result.values()):
    raise ValueError('Non-finite decoded driving output')
  return result


def load(key, width, height, validate_device, shared):
  entry = packages.MODELS[key]
  big = entry['big']
  name = f"{'big_' if big else ''}driving_warp_{width}x{height}_tinygrad.pkl"
  root = library.directory()
  model, warp = library.model_file(key), packages.warp_dir(root) / name
  if name not in packages.WARPS or library.digest(model) != entry['sha256'] or library.digest(warp) != packages.WARPS[name][0]:
    raise ValueError('Unverified openpilot 1.0 artifact')
  runtime = root / packages.RUNTIME
  if big:
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    from openpilot.selfdrive.modeld.egpu_power_guard import configure_guarded_load, attach
    claim_gpu_owner()
    cap = configure_guarded_load()
  sys.path.insert(0, str(runtime))
  os.environ.update(DEV='USB+AMD:LLVM' if big else 'QCOM', GMMU='0')
  import tinygrad
  if not Path(tinygrad.__file__).resolve().is_relative_to(runtime.resolve()):
    raise RuntimeError('Wrong tinygrad runtime')
  guard = None
  if big:
    gpu = tinygrad.Device['AMD']
    if (gpu.is_usb() if callable(gpu.is_usb) else gpu.is_usb) is not True:
      raise RuntimeError('Chestnut required')
    guard = attach(gpu, cap)
    if validate_device is not None:
      validate_device(gpu)
  from examples.openpilot import helpers
  if not Path(helpers.__file__).resolve().is_relative_to(runtime.resolve()):
    raise RuntimeError('Wrong openpilot model loader')
  with warp.open('rb') as f:
    camera = pickle.load(f)
  engine = Engine(helpers.load_pickle(model, out_of_band=True), camera, width, height, big, shared, guard)
  if guard is not None:
    guard.check()
  return engine


def compile_copy(tensor):
  from tinygrad import Tensor
  from tinygrad.engine.jit import CapturedJit
  fn, buffers = Tensor.export(tensor)
  captured = CapturedJit(tensor, Tensor.compile(fn), buffers, [], [], {})
  return lambda: captured([], {})


def bind_static(jit, **inputs):
  # The pinned TinyJit normally reconstructs and checks these UOps on every call.
  # Bind only concrete buffer sets, retaining CapturedJit's alias and queue handling.
  from tinygrad.engine.jit import _prepare_jit_inputs
  bufs, values, names, specs = _prepare_jit_inputs((), inputs)
  captured = jit.captured
  if values or names != captured.expected_names or specs != captured.expected_input_info:
    raise ValueError('Unexpected static JIT signature')
  return lambda: captured(bufs, values)


class Engine:
  _road_key, _wide_key = 'img', 'big_img'

  def __init__(self, jit, warp, width, height, big, shared, guard):
    from tinygrad import Tensor, dtypes
    from tinygrad.codegen.compile import lower_and_compile
    from tinygrad.uop.ops import UOp

    stride, y, uv, _ = get_nv12_info(width, height)
    frame_size = stride * (y + uv)
    state, self.count = check_specs(jit, warp, big, frame_size)
    if big and guard is None:
      raise RuntimeError('Springbok requires a power monitor')
    self.chestnut, self.adapter, self.guard = big, self, guard
    self.parser = Parser()
    self.previous = np.zeros(8, np.float32)
    self.model, self.warp = jit['run'], warp['run']
    for run in (self.model, self.warp):
      run.captured._linear = lower_and_compile(run.captured._linear)

    def allocate(spec):
      shape, dtype, device = spec
      return Tensor(np.zeros(shape, dtype), device=device).realize()

    self.history = {k: allocate(v) for k, v in state.items()}
    self.outputs = {k: allocate(v) for k, v in jit['output_specs'].items()}
    self.read = compile_copy(self.outputs['outputs'].to('CPU')) if big else None
    self.read_buffer = None if big else self.outputs['outputs']._buffer()
    # Four float inputs aligned to 128 bytes, then two padded NV12 images.
    length = packages.HOST_HEADER + 2*frame_size
    if shared is not None and len(shared) != length:
      raise ValueError('Unexpected shared frame length')
    self.direct = shared is not None
    self.host = np.frombuffer(shared, np.uint8) if self.direct else np.zeros(length, np.uint8)
    self.frames = self.host[packages.HOST_HEADER:].reshape(2, frame_size)
    self.device = Tensor(self.host, device='NPY').to(jit['input_specs']['new_img'][2])
    if big:
      self.upload = compile_copy(self.device)
    else:
      # A QCOM allocation exposes a CPU mapping. Copy only after the prior
      # synchronized readback, never import a file-backed CPU pointer into KGSL.
      self.device.realize()
      mapped = self.device._buffer()._host_mv()
      if mapped is None:
        raise ValueError('Scarab requires a host-visible QCOM input buffer')
      target = np.frombuffer(mapped, np.uint8).reshape(self.host.shape)
      self.upload = partial(np.copyto, target, self.host)
    self.upload()
    self.numpy_inputs, self.inputs = {}, {}
    for i, (name, shape) in enumerate([('tfm', (2, 3, 3)), ('desire', (8,)), ('traffic_convention', (1, 2)), ('action_t', (1, 2))]):
      view = np.ndarray(shape, dtype=np.float32, buffer=self.host, offset=128*i)
      self.numpy_inputs[name] = view
      buf = self.device._buffer().view(view.nbytes, 128*i).ensure_allocated()
      self.inputs[name] = Tensor(UOp.from_buffer(buf, dtypes.float32)).reshape(shape)
    buf = self.device._buffer().view(self.frames.nbytes, packages.HOST_HEADER).ensure_allocated()
    self.warp_inputs = dict(M_inv=self.inputs.pop('tfm'), input_frame=Tensor(UOp.from_buffer(buf, dtypes.uint8)).reshape(self.frames.shape))

    self.fixed_warp = None if big else bind_static(self.warp, **self.warp_inputs)
    self.steps = [None, None]
    self.phase = 0

  def reset(self):
    self.steps = [None, None]
    self.phase = 0
    self.host.fill(0)
    self.previous.fill(0)
    for tensor in self.history.values():
      tensor.assign(0).realize()

  def run(self, frames, transforms, inputs):
    for i, name in enumerate((self._road_key, self._wide_key)):
      if not self.direct:
        self.frames[i] = np.frombuffer(frames[name], np.uint8, self.frames.shape[1])
      self.numpy_inputs['tfm'][i] = transforms[name].reshape(3, 3)
    desire = inputs['desire_pulse'].copy()
    desire[0] = 0
    self.numpy_inputs['desire'][:] = np.where(desire-self.previous > .99, desire, 0.)
    for name in ('action_t', 'traffic_convention'):
      self.numpy_inputs[name][:] = inputs[name]
    if not np.isfinite(self.host[:packages.HOST_HEADER].view(np.float32)).all() or not np.isfinite(desire).all():
      raise ValueError('Non-finite driving input')
    if self.guard is not None:
      self.guard.check()
    self.upload()
    if self.read_buffer is None:
      self.model(new_img=self.warp(**self.warp_inputs), output_buffers=self.outputs, **self.inputs, **self.history)
      raw = self.read().numpy()
    else:
      warped = self.fixed_warp()
      if self.steps[self.phase] is None:
        self.steps[self.phase] = bind_static(self.model, new_img=warped, output_buffers=self.outputs, **self.inputs, **self.history)
      self.steps[self.phase]()
      # Synchronize the QCOM queue and snapshot once. Parser mutates logits.
      raw = np.frombuffer(self.read_buffer.as_memoryview(), np.float32).reshape(1, self.count)
    if self.guard is not None:
      self.guard.check()
    snapshot = raw.flatten() if os.getenv('SEND_RAW_PRED') else None
    result = decode(self.parser, raw, self.count)
    if snapshot is not None:
      result['raw_pred'] = snapshot
    self.previous[:] = desire
    if self.read_buffer is not None:
      self.phase ^= 1
    for name in self.history:
      key = 'next_'+name
      self.history[name], self.outputs[key] = self.outputs[key], self.history[name]
    return result
