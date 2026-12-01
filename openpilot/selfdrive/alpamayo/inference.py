"""Source revisions and device requirements for the isolated Alpamayo runtime."""
import hashlib
from pathlib import Path
import subprocess

TINYGRAD_REVISION = '89846dcfb383a98ee01cfec3bba440ae7dcf9b1e'
NVIDIA_REVISION = '02f55a7aeabc1a2b9f7a80445c08e40bddc89f5e'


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


def verify_runtime():
  import alpamayo2_edge
  import tinygrad
  sources = ((Path(tinygrad.__file__).resolve().parents[1], TINYGRAD_REVISION),
             (Path(alpamayo2_edge.__file__).resolve().parents[2], NVIDIA_REVISION))
  for root, expected in sources:
    revision = subprocess.check_output(['git', '-C', str(root), 'rev-parse', 'HEAD'], text=True).strip()
    if revision != expected:
      raise RuntimeError(f'Alpamayo requires isolated source revision {expected}')
    if subprocess.check_output(['git', '-C', str(root), 'status', '--porcelain', '--untracked-files=no'], text=True).strip():
      raise RuntimeError(f'Modified runtime source: {root.name}')
