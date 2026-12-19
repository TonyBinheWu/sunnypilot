"""sunnypilot plain artifact worker. Keep the selector's tinygrad out of the primary interpreter."""
import mmap
from multiprocessing.connection import Connection
import os
import sys
import threading
import time

from openpilot.common import sunny_models as library


def watch_parent(pid):
  while os.getppid() == pid:
    time.sleep(.2)
  os._exit(1)


def load_engine(key, w, h, validate_device=None):
  entry = library.catalog()[key]
  model = library.model_file(key)
  big = entry['big']
  warp = library.warp_directory() / f"{'big_' if big else ''}driving_warp_{w}x{h}_tinygrad.pkl"
  if library.digest(model) != entry['sha256'] or library.digest(warp) != library.WARPS[warp.name][0]:
    raise ValueError('sunnypilot model or camera kernel checksum mismatch')
  if big:
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    from openpilot.common import device_inference
    from openpilot.selfdrive.modeld.egpu_power_guard import configure_etcw_load, configure_guarded_load
    claim_gpu_owner()
    if library.is_etcw(key) and device_inference.C4:
      cap, supply = configure_etcw_load(lat2v3=key == library.LAT2V_3)
    else:
      cap, supply = configure_guarded_load(), None
  sys.path.insert(0, str(library.runtime()))
  os.environ.update(DEV='USB+AMD:LLVM' if big else 'QCOM', GMMU='0', JIT_BATCH_SIZE='0')
  from tinygrad import Device
  import tinygrad
  from pathlib import Path
  if not Path(tinygrad.__file__).resolve().is_relative_to(library.runtime().resolve()):
    raise RuntimeError('Incorrect tinygrad runtime')
  from openpilot.sunnypilot.modeld_v2.helpers import load_model, patch_fetch_fw
  patch_fetch_fw()
  from openpilot.sunnypilot.modeld_v2.frame_fusion import fused_with_warp
  from openpilot.sunnypilot.modeld_v2.model_adapters import get_model_adapter
  from openpilot.sunnypilot.modeld_v2.inference import Inference
  if big:
    from openpilot.selfdrive.modeld.egpu_power_guard import attach
    usb = Device['AMD'].is_usb
    if (usb() if callable(usb) else usb) is not True:
      raise RuntimeError('USB AMD backend required')
    guard = attach(Device['AMD'], cap, expected_direct=supply)
    if key == library.LAT2V_3 and supply is not None:
      from openpilot.selfdrive.modeld.egpu_power_guard import limit_lat2v3_boost
      limit_lat2v3_boost(Device['AMD'], guard)
  if validate_device is not None:
    validate_device(Device['AMD'])
  device = 'AMD' if big else 'QCOM'
  jits = load_model(str(model), extend=fused_with_warp(int(w), int(h), big))
  adapter = get_model_adapter(jits, int(w), int(h), device, device, jits['metadata'].get('warp_dev',device), big)
  engine = Inference(adapter, entry)
  if big:
    guard.check()
    engine.power_guard = guard
    if supply is not None:
      engine.guard = guard
  return engine


def camera_bytes(adapter, allocation):
  # Legacy QCOM constructs a full-size Tensor. Only expose a shorter view
  # when the consumer explicitly copies the two aligned NV12 planes.
  stride, rows, uv_rows, size = adapter.nv12_info
  if size != allocation:
    raise ValueError('camera allocation mismatch')
  planes = stride * (rows + uv_rows)
  if adapter.frame_copy_size == planes and (
      (adapter.is_native and adapter.warp_frame_size == planes) or
      (not adapter.is_native and adapter.chestnut and hasattr(adapter, 'frame_slots'))):
    return planes
  return size


def bind_packed_frames(adapter, shared, count, tensor):
  """Place ETCW's exact host packet in the IPC mapping. Never remap paired replay or split inputs."""
  import numpy as np
  if not adapter.chestnut or not adapter.is_native or adapter.split:
    return None
  old = adapter.packed_input
  head = old.nbytes - 2 * count
  if (head < 0 or head > 65536 or old.nbytes > len(shared) or old.dtype != np.uint8 or not old.flags.c_contiguous
      or adapter.frames.shape != (2, count) or not adapter.frames.flags.c_contiguous
      or adapter.frames.ctypes.data != old.ctypes.data + head
      or list(adapter._vision_input_names) != [adapter._road_key, adapter._wide_key]):
    return None
  packet = np.frombuffer(shared, np.uint8, old.nbytes)
  views = {}
  for name, v in adapter.numpy_inputs.items():
    offset = v.ctypes.data - old.ctypes.data
    if offset < 0 or offset + v.nbytes > head or not v.flags.c_contiguous:
      return None
    views[name] = np.ndarray(v.shape, v.dtype, buffer=packet, offset=offset)
  packet[:] = old
  host = tensor(packet, device='NPY')
  # Some tensor constructors materialize their own copy. In that case the
  # old path must keep copying fresh frames instead of replaying the warmup.
  mapped = np.frombuffer(host._buffer().as_memoryview(allow_zero_copy=True), np.uint8)
  if mapped.shape != packet.shape or mapped.ctypes.data != packet.ctypes.data:
    return None
  adapter.packed_input, adapter.host = packet, host
  adapter.frames = packet[head:].reshape(2, count)
  adapter.numpy_inputs.update(views)  # Inference holds the same dict.
  return head


def main():
  key, w, h, socket_fd, file_fd, parent, *options = sys.argv[1:]
  threading.Thread(target=watch_parent, args=(int(parent),), daemon=True).start()
  conn = Connection(int(socket_fd))
  try:
    import numpy as np
    engine = load_engine(key, int(w), int(h))
    from tinygrad import Device
    from openpilot.selfdrive.modeld.gpu_workload import GpuWorkload
    workload = GpuWorkload(Device["AMD"], key) if engine.chestnut else None
    adapter = engine.adapter
    shared = mmap.mmap(int(file_fd), 0)
    size = len(shared) // 2
    count = camera_bytes(adapter, size)
    frames = {name: np.frombuffer(shared, np.uint8, count, i * size)
              for i, name in enumerate((adapter._road_key, adapter._wide_key))}
    direct = None
    if options == ['--packed'] and key == library.ETCW and engine.chestnut:
      from tinygrad import Tensor
      direct = bind_packed_frames(adapter, shared, count, Tensor)
      if direct is not None:
        frames = {}  # Both NV12 planes are already in the captured host packet.
    # Exercise the selected model's actual output contract before declaring it loadable.
    dummy = {'desire_pulse': np.zeros(8), 'lateral_control_params': np.zeros(2),
             'action_t': np.zeros(2), 'traffic_convention': np.array([1., 0.])}
    transforms = {name: np.eye(3, dtype=np.float32) for name in ('img', 'big_img')}
    # Exercise consecutive queue submissions and AMD readback before handing
    # the worker to modeld. A single successful warp does not cover frame two.
    for _ in range(3 if engine.chestnut else 1):
      if engine.chestnut:
        engine.power_guard.check()
      engine.run(frames, transforms, dummy)
      if engine.chestnut and Device['AMD'].error_state.host.view(fmt='q')[0]:
        raise RuntimeError('AMD runtime error during sunnypilot warmup')
    if workload:
      engine.power_guard.check()
    engine.reset()
    conn.send((True, {'views': [k for k in ('nav_map', 'navigation') if k in adapter.numpy_inputs],
                      'camera_bytes': count, **({'packed_offset': direct} if direct is not None else {})}))
    while True:
      cmd = conn.recv()
      if isinstance(cmd, str) and cmd == 'reset':
        engine.reset()
        conn.send((True, None))
      else:
        started = time.monotonic()
        if workload:
          engine.power_guard.check()
        paired = len(cmd) == 4 and cmd[0] == 'paired'
        output = engine.run(frames, *(cmd[2:] if paired else cmd))
        if workload:
          engine.power_guard.check()
        if engine.chestnut and Device['AMD'].error_state.host.view(fmt='q')[0]:
          raise RuntimeError('AMD runtime error')
        conn.send((True, (cmd[1], output) if paired else output))
        if workload:
          workload.completed(started, time.monotonic(), power=engine.power_guard.last)
  except (EOFError, BrokenPipeError):
    pass
  except Exception as exc:
    conn.send((False, str(exc)))
  finally:
    conn.close()
    if library.is_etcw(key):
      # The native bridge monitor must exit with its owner before libusb teardown.
      os._exit(0)


if __name__ == '__main__':
  main()
