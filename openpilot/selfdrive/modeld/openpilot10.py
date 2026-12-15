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
      warp['input_specs'] != {'input_frame': ((2, frame_size), '|u1', 'QCOM'), 'M_inv': ((2, 3, 3), '<f4', 'QCOM')}):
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


def pack_heads(raw, count):
  # Reject invalid hidden state too, even though only driving heads cross IPC.
  if raw.shape != (1, count) or raw.dtype != np.float32 or count < sum(HEADS.values()):
    raise ValueError('Invalid Springbok output layout')
  validate_compiled_output(raw, count)
  return raw[0, :sum(HEADS.values())].tobytes()


def unpack_heads(parser, payload):
  width = sum(HEADS.values())
  if not isinstance(payload, bytes) or len(payload) != width * 4:
    raise ValueError('Invalid Springbok response')
  return decode(parser, np.frombuffer(payload, np.float32).copy().reshape(1, width), width)


def load(key, width, height, validate_device, shared):
  entry = packages.MODELS[key]
  big = entry['big']
  name = f'driving_warp_{width}x{height}_tinygrad.pkl'
  root = library.directory()
  model, warp = library.model_file(key), packages.warp_dir(root) / name
  if name not in packages.WARPS or library.digest(model) != entry['sha256'] or library.digest(warp) != packages.WARPS[name][0]:
    raise ValueError('Unverified openpilot 1.0 artifact')
  runtime = root / packages.RUNTIME
  if big:
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    from openpilot.selfdrive.modeld.egpu_power_guard import configure_springbok_load, attach
    claim_gpu_owner()
    cap, direct = configure_springbok_load()
  sys.path.insert(0, str(runtime))
  os.environ.update(DEV='USB+AMD:LLVM' if big else 'QCOM', GMMU='0')
  import tinygrad
  if not Path(tinygrad.__file__).resolve().is_relative_to(runtime.resolve()):
    raise RuntimeError('Wrong tinygrad runtime')
  guard = None
  if big:
    from tinygrad.runtime.ops_amd import AMDDevice
    AMDDevice.wait_timeout_ms = 3000  # Upstream driver wait. Parent frame deadline remains 35 ms.
    gpu = tinygrad.Device['AMD']
    if (gpu.is_usb() if callable(gpu.is_usb) else gpu.is_usb) is not True:
      raise RuntimeError('Chestnut required')
    guard = attach(gpu, cap, expected_direct=direct)
    if validate_device is not None:
      validate_device(gpu)
  from examples.openpilot import helpers
  if not Path(helpers.__file__).resolve().is_relative_to(runtime.resolve()):
    raise RuntimeError('Wrong openpilot model loader')
  with tinygrad.Context(DEV='QCOM'), warp.open('rb') as f:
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
  phase_marker = None
  _road_key, _wide_key = 'img', 'big_img'

  def __init__(self, jit, warp, width, height, big, shared, guard):
    from tinygrad import Context, Tensor, dtypes
    from tinygrad.codegen.compile import lower_and_compile
    from tinygrad.uop.ops import UOp

    stride, y, uv, _ = get_nv12_info(width, height)
    frame_size = stride * (y + uv)
    state, self.count = check_specs(jit, warp, big, frame_size)
    if big and guard is None:
      raise RuntimeError('Springbok requires a power monitor')
    self.chestnut, self.adapter, self.guard = big, self, guard
    self.phase_marker = getattr(guard, 'phase', None)
    self.parser = Parser()
    self.previous = np.zeros(8, np.float32)
    self.model, self.warp = jit['run'], warp['run']
    self.model.captured._linear = lower_and_compile(self.model.captured._linear)
    with Context(DEV='QCOM'):
      self.warp.captured._linear = lower_and_compile(self.warp.captured._linear)

    def allocate(spec):
      shape, dtype, device = spec
      return Tensor(np.zeros(shape, dtype), device=device).realize()

    self.history = {k: allocate(v) for k, v in state.items()}
    self.outputs = {k: allocate(v) for k, v in jit['output_specs'].items()}
    self.read = compile_copy(self.outputs['outputs'].to('CPU')) if big else None
    self.cpu_copy = None
    self.read_buffer = None if big else self.outputs['outputs']._buffer()
    # Four float inputs aligned to 128 bytes, then two padded NV12 images.
    length = packages.HOST_HEADER + 2*frame_size
    if shared is not None and len(shared) != length:
      raise ValueError('Unexpected shared frame length')
    self.direct = shared is not None
    self.host = np.frombuffer(shared, np.uint8) if self.direct else np.zeros(length, np.uint8)
    self.frames = self.host[packages.HOST_HEADER:].reshape(2, frame_size)
    # Both backends run the verified camera warp on the C4. Keep the
    # 3.2 MB NV12 pair local and send only a packed 384 KiB image + header.
    with Context(DEV='QCOM'):
      self.camera = Tensor(np.zeros_like(self.host), device='QCOM').realize()
      mapped = self.camera._buffer()._host_mv()
      if mapped is None:
        raise ValueError('Camera warp requires host-visible QCOM input')
      self.upload = partial(np.copyto, np.frombuffer(mapped, np.uint8), self.host)

    def view(tensor, offset, shape, dtype):
      buf = tensor._buffer().view(int(np.prod(shape))*dtype.itemsize, offset).ensure_allocated()
      return Tensor(UOp.from_buffer(buf, dtype)).reshape(shape)

    self.device = self.camera
    if big:
      self.image = np.zeros(packages.HOST_HEADER + 2*6*128*256, np.uint8)
      self.device = Tensor(self.image, device='NPY').to('AMD')
      self.send = compile_copy(self.device)
      self.send()
      self.new_img = view(self.device, packages.HOST_HEADER, (2, 6, 128, 256), dtypes.uint8)
    self.numpy_inputs, self.inputs = {}, {}
    self.numpy_inputs['tfm'] = np.ndarray((2, 3, 3), dtype=np.float32, buffer=self.host)
    for i, (name, shape) in enumerate([('desire', (8,)), ('traffic_convention', (1, 2)), ('action_t', (1, 2))], 1):
      self.numpy_inputs[name] = np.ndarray(shape, dtype=np.float32, buffer=self.host, offset=128*i)
      self.inputs[name] = view(self.device, 128*i, shape, dtypes.float32)
    with Context(DEV='QCOM'):
      self.fixed_warp = bind_static(self.warp, M_inv=view(self.camera, 0, (2, 3, 3), dtypes.float32),
                                    input_frame=view(self.camera, packages.HOST_HEADER, self.frames.shape, dtypes.uint8))
    self.steps = [None, None]
    self.phase = 0

  def reset(self):
    self.steps = [None, None]
    self.phase = 0
    self.host.fill(0)
    self.previous.fill(0)
    for tensor in self.history.values():
      tensor.assign(0).realize()
    if self.chestnut:
      # Rebind both history directions after reset, outside the live frame.
      # Device synchronization also drains all pending history zero fills.
      from tinygrad import Device
      self.steps[0] = bind_static(self.model, new_img=self.new_img, output_buffers=self.outputs, **self.inputs, **self.history)
      reverse_history = {k: self.outputs['next_'+k] for k in self.history}
      reverse_outputs = {**self.outputs, **{'next_'+k: v for k, v in self.history.items()}}
      self.steps[1] = bind_static(self.model, new_img=self.new_img, output_buffers=reverse_outputs, **self.inputs, **reverse_history)
      Device['AMD'].synchronize()
      self.guard.check()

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
    if inputs.get('springbok_packed') is True:
      if not self.chestnut or not self.direct:
        raise ValueError('Packed images require shared Springbok transport')
      self.image[:] = self.host[:self.image.size]
    else:
      self.upload()
      warped = self.fixed_warp()
      if self.read_buffer is None:
        if warped.shape != (2, 6, 128, 256) or warped.dtype != self.new_img.dtype:
          raise ValueError('Unexpected QCOM warp output')
        self.image[:packages.HOST_HEADER] = self.host[:packages.HOST_HEADER]
        self.image[packages.HOST_HEADER:] = np.frombuffer(warped._buffer().as_memoryview(), np.uint8)
    if self.read_buffer is None:
      # Host submission windows only. These do not assert GPU completion.
      if self.phase_marker is not None:
        self.phase_marker(1)
      self.send()
      warped = self.new_img
    if self.steps[self.phase] is None:
      self.steps[self.phase] = bind_static(self.model, new_img=warped, output_buffers=self.outputs, **self.inputs, **self.history)
    if self.phase_marker is not None:
      self.phase_marker(2)
    self.steps[self.phase]()
    if self.read_buffer is None:
      if self.phase_marker is not None:
        self.phase_marker(3)
      copied = self.read()
      if self.cpu_copy is None or self.cpu_copy[0] is not copied:
        self.cpu_copy = copied, copied._buffer()
      # Preserve synchronization and a private snapshot before the parser mutates logits.
      raw = np.frombuffer(self.cpu_copy[1].as_memoryview(), np.float32).reshape(1, self.count)
    else:
      # Synchronize the QCOM queue and snapshot once. Parser mutates logits.
      raw = np.frombuffer(self.read_buffer.as_memoryview(), np.float32).reshape(1, self.count)
    if self.phase_marker is not None:
      self.phase_marker(4)
    if self.guard is not None:
      self.guard.check()
    if self.phase_marker is not None:
      self.phase_marker(5)
    snapshot = raw.flatten() if os.getenv('SEND_RAW_PRED') else None
    if self.chestnut and snapshot is None and inputs.get('springbok_heads') is True:
      result = pack_heads(raw, self.count)
    else:
      result = decode(self.parser, raw, self.count)
    if snapshot is not None:
      result['raw_pred'] = snapshot
    self.previous[:] = desire
    self.phase ^= 1
    for name in self.history:
      key = 'next_'+name
      self.history[name], self.outputs[key] = self.outputs[key], self.history[name]
    return result
