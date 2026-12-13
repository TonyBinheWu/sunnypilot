"""Source revisions and device requirements for the isolated Alpamayo runtime."""
from functools import partial
import contextlib
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time

TINYGRAD_REVISION = '89846dcfb383a98ee01cfec3bba440ae7dcf9b1e'
NVIDIA_REVISION = '02f55a7aeabc1a2b9f7a80445c08e40bddc89f5e'
WEIGHT_CHUNK_BYTES = 8 << 20
HASH_BLOCK_WORDS = (1 << 20) // 4


def trim_startup_heap():
  """Return free native heap pages during startup, before live inference begins."""
  if sys.platform == 'linux':
    import ctypes
    with contextlib.suppress(AttributeError, OSError):
      trim = ctypes.CDLL(None).malloc_trim
      trim.argtypes = (ctypes.c_size_t,)
      trim.restype = ctypes.c_int
      trim(0)


class ResourceShortage(RuntimeError):
  def __init__(self, resource, available, required):
    self.snapshot = dict(resource=resource, available_bytes=available, required_bytes=required)
    super().__init__(f'{resource} reserve: {available} bytes available, {required} required')


def check_llvm():
  import ctypes
  from tinygrad.runtime.autogen import llvm
  major, minor, patch = (ctypes.c_uint32() for _ in range(3))
  llvm.LLVMGetVersion(ctypes.byref(major), ctypes.byref(minor), ctypes.byref(patch))
  if major.value != 22:
    raise RuntimeError(f'Selected arithmetic requires LLVM22; found {major.value}')


def chestnut_vram(device):
  if device.arch != 'gfx1200' or str(device.renderer.target) != 'USB+AMD:LLVM:gfx1200':
    raise ValueError('Selected inference requires USB+AMD:LLVM:gfx1200')
  # The pinned AM driver reads RCC_CONFIG_MEMSIZE in MiB, before subtracting its allocator reserve.
  reported = getattr(device.iface.dev_impl, 'vram_size', None)
  if type(reported) is not int or reported <= 0 or reported % (1 << 20):
    raise ValueError(f'Invalid gfx1200 Chestnut VRAM reading from RCC_CONFIG_MEMSIZE: {reported!r} bytes')
  # Mesa's ac_gpu_info.c::fix_vram_size rounds firmware-reported VRAM up to a 256 MiB boundary.
  granularity = 256 << 20
  nominal = ((reported + granularity - 1) // granularity) * granularity
  if nominal not in (8 << 30, 16 << 30):
    raise ValueError(f'gfx1200 Chestnut reported {reported} bytes ({reported >> 20} MiB) of VRAM. lat2v supports 8 or 16 GiB cards.')
  return reported, nominal


def sha(path):
  with Path(path).open('rb') as stream:
    return hashlib.file_digest(stream, 'sha256').hexdigest()


def _copy_weight_chunks(source, nbytes, copy, synchronize):
  # Keep a single staging allocation alive until the DMA using it has completed. No read-ahead
  # worker or second buffer competes with the tokenizer and the onroad processes for host RAM.
  chunk = memoryview(bytearray(min(WEIGHT_CHUNK_BYTES, nbytes)))
  offset = 0
  while offset < nbytes:
    count = source.readinto(chunk[:min(len(chunk), nbytes-offset)])
    if not count:
      raise ValueError('FP8 weight size differs')
    copy(offset, chunk[:count])
    synchronize()
    offset += count
  if source.read(1):
    raise ValueError('FP8 weight size differs')


def _stream_weights(source, nbytes, copy, synchronize, chunk_size):
  """Overlap file reads with USB DMA. One issuer and one transfer in flight.
  Never reuse a source buffer before the corresponding device fence.
  """
  from concurrent.futures import ThreadPoolExecutor
  if chunk_size <= 0 or nbytes <= 0:
    raise ValueError('invalid upload size')
  def read_full(view):
    pos = 0
    while pos < len(view):
      count = source.readinto(view[pos:])
      if not count:
        raise ValueError('FP8 weight size differs')
      pos += count
    return view

  buffers = [memoryview(bytearray(min(chunk_size, nbytes))) for _ in range(2)]
  with ThreadPoolExecutor(max_workers=1, thread_name_prefix='lat2v-weights') as reader:
    pending = reader.submit(read_full, buffers[0])
    for i, offset in enumerate(range(0, nbytes, chunk_size)):
      ready = pending.result()
      remaining = nbytes - offset - len(ready)
      if remaining:
        pending = reader.submit(read_full, buffers[(i + 1) % 2][:min(remaining, chunk_size)])
      copy(offset, ready)
      synchronize()
  if source.read(1):
    raise ValueError('FP8 weight size differs')


# The pinned USB backend uses two 256 KiB SRAM halves, each reserving 512
# bytes. Keep a Gen 1 submission in one window and align the next view to 4 KiB.
GEN1_BLOCK = (2 * (0x40000 - 512)) & ~4095


def _guarded_upload(source, nbytes, copy, synchronize, guard):
  from openpilot.selfdrive.modeld.egpu_power_guard import PowerFault, latch_trip

  def check_power():
    guard.check()
    if guard.cap != 100:
      latch_trip()
      raise PowerFault('lat2v power derated during weight transfer')

  if guard.link_mbps < 5000:
    raise PowerFault('lat2v requires SuperSpeed')
  block = GEN1_BLOCK
  if guard.link_mbps >= 10000:
    block = WEIGHT_CHUNK_BYTES // 2
    if os.sysconf('SC_AVPHYS_PAGES') * os.sysconf('SC_PAGE_SIZE') >= (512 << 20):
      block = WEIGHT_CHUNK_BYTES
  check_power()
  print(f'lat2v FP8 upload start bytes={nbytes} block={block} USB={guard.link_mbps}', file=sys.stderr, flush=True)
  started = last_check = time.monotonic()
  completed = 0
  slowest = 0.
  next_log = 256 << 20
  def fence():
    nonlocal last_check, completed, next_log
    completed = min(nbytes, completed + block)
    now = time.monotonic()
    # A check here runs only after the previous DMA has released its source.
    # The independent bridge thread remains armed throughout the transfer.
    if now - last_check >= .020 or completed == nbytes:
      check_power()
      last_check = now
    if completed >= next_log:
      # A native interlock can terminate this process before exception handling.
      print(f'lat2v FP8 fenced bytes={completed}/{nbytes}', file=sys.stderr, flush=True)
      next_log += 256 << 20

  def submit(offset, view):
    nonlocal slowest
    assert offset == completed
    begin = time.monotonic()
    with guard.transfer_slot():
      copy(offset, view)
      synchronize()
    slowest = max(slowest, time.monotonic() - begin)

  try:
    _stream_weights(source, nbytes, submit, fence, block)
  except Exception:
    print(f'lat2v FP8 transfer stopped after {completed}/{nbytes} bytes', file=sys.stderr, flush=True)
    raise
  elapsed = time.monotonic() - started
  if elapsed > 0:
    guard.upload_mbps = round(nbytes * 8 / elapsed / 1e6, 1)
    print(f'lat2v FP8 upload {guard.upload_mbps} Mbit/s including reads and fences, slowest block including fence {slowest*1000:.2f} ms',
          file=sys.stderr, flush=True)


def _upload_weights(source, nbytes, proofs):
  from tinygrad import Device
  from tinygrad.device import Buffer
  from openpilot.selfdrive.alpamayo.selected import weights
  if nbytes <= 0 or os.fstat(source.fileno()).st_size != nbytes:
    raise ValueError('FP8 weight size differs')
  storage = Buffer(Device.DEFAULT, nbytes).ensure_allocated()
  def copy(offset, data):
    storage.view(len(data), offset).ensure_allocated().copy_from(Buffer('NPY', len(data), opaque=data))
  device = Device[storage.device]
  guard = getattr(device, 'carrot_power_guard', None)
  if guard is None:
    _copy_weight_chunks(source, nbytes, copy, device.synchronize)
  else:
    _guarded_upload(source, nbytes, copy, device.synchronize, guard)
  # Staging is out of scope before the original GPU leaf digests and remainder comparison allocate their own buffers.
  source.seek(nbytes - nbytes % (weights._LEAF * weights._LANES))
  weights._verify_storage(storage, nbytes, proofs, source.read())
  return storage


def _weight_word_hash(halves, multiplier):
  """Compute the original position-weighted uint32 sum with at most 1 MiB of scratch."""
  import numpy as np
  words = halves[:(len(halves)//2)*2].view(np.uint32)
  mask = (1 << 32) - 1
  weights = np.arange(min(len(words), HASH_BLOCK_WORDS), dtype=np.uint32)
  weights *= np.uint32(multiplier)
  weights += np.uint32(1)
  total = 0
  for start in range(0, len(words), HASH_BLOCK_WORDS):
    chunk = words[start:start+HASH_BLOCK_WORDS]
    # weights[j] is j*m+1. Add start*m to each coefficient to recover its global index.
    total += int(np.dot(chunk, weights[:len(chunk)])) + ((start*multiplier) & mask)*int(chunk.sum(dtype=np.uint32))
  if len(halves) % 2:
    total += int(halves[-1]) * (len(words)*multiplier + 1)  # zero high half of the last word
  return total & mask


def verify_checkout(root, expected):
  revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
  if revision != expected:
    raise RuntimeError(f'Alpamayo requires isolated source revision {expected}')
  if subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
    raise RuntimeError(f'Modified runtime source: {root.name}')


def verify_nvidia_source():
  import alpamayo2_edge
  verify_checkout(Path(alpamayo2_edge.__file__).resolve().parents[2], NVIDIA_REVISION)


def verify_runtime():
  import tinygrad
  verify_checkout(Path(tinygrad.__file__).resolve().parents[1], TINYGRAD_REVISION)
  verify_nvidia_source()
  from openpilot.common.device_inference import C4
  if C4:
    # Called after the pinned environment is set, before the frozen adapter
    # opens the GPU. Use the same Device singleton and owner throughout.
    from openpilot.selfdrive.alpamayo.selected.runtime import require_firmware
    from openpilot.selfdrive.modeld.egpu_power_guard import attach, power_limit, preflight, PowerFault
    from openpilot.selfdrive.modeld.precompiled_worker import claim_gpu_owner
    if (os.environ.get('AM_POWER_LIMIT') != '100' or os.environ.get('AM_PERF_LEVEL') != 'auto' or
        os.environ.get('DEV') != 'USB+AMD:LLVM' or power_limit() < 100):
      raise PowerFault('unqualified lat2v power profile')
    require_firmware(os.environ['XDG_CACHE_HOME'])
    claim_gpu_owner()
    preflight()
    from tinygrad import Device
    device = Device[Device.DEFAULT]
    chestnut_vram(device)
    device.carrot_power_guard = attach(device, 100)
  # ShadowAdapter invokes this inside its dedicated process after setting the pinned environment.
  # Bound the host staging and reference checksum scratch. GPU verification, packing and graphs remain upstream.
  from openpilot.selfdrive.alpamayo.selected import weights
  weights._upload_bulk = _upload_weights
  weights._word_hash = partial(_weight_word_hash, multiplier=weights.HASH_MULTIPLIER)
