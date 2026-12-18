"""Pinned C4 dual-front Alpamayo projection. The shared checkpoint always stays immutable."""
import hashlib
import io
import zipfile

from openpilot.common import sunny_models as sunny
from openpilot.selfdrive.alpamayo import install

TAG = 'alpamayo-2-edge-c4-r1'
URL = f'https://github.com/TonyBinheWu/sunnypilot/releases/download/{TAG}/{TAG}.zip'
SIZE = 4405
SHA256 = 'f375483216477cfd4e449dc34663f99738dde97ddbeb2551eeb2b5dcbe400b94'
BASE = '0945a7197441d232064849a7b2cefc5114f57d3bf6a5fa8a6c0478f35a3e646c'
ORIGINAL = '563aab19038a3dfdb48abd94b633b36625f8f8b7c0244eaeb05cdea73b1872bb'
TUNED = '466ca2e8b93a480c47ecc6fcd3b3ab9c33603144ee8623d566e65e5a97cb134b'
WEIGHT = 'expert.action_out_proj.weight'


def path():
  return install.ROOT / 'models' / (TAG + '.zip')


def payload():
  with path().open('rb') as stream:
    data = stream.read(SIZE + 1)
  if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
    raise ValueError('Alpamayo C4 release checksum mismatch')
  with zipfile.ZipFile(io.BytesIO(data)) as package:
    row = package.read('accel.bf16')
  if len(row) != 1024:
    raise ValueError('Invalid C4 projection length')
  return row


def ready():
  try:
    payload()
    return True
  except (OSError, ValueError, zipfile.BadZipFile, KeyError):
    return False


def install_head(current):
  if current():
    sunny.download(URL, SHA256, path(), current, SIZE, size=SIZE)


def projection(original, row):
  if len(original) != 2048 or hashlib.sha256(original).hexdigest() != ORIGINAL:
    raise ValueError('Unexpected base action projection')
  result = row + original[1024:]
  if hashlib.sha256(result).hexdigest() != TUNED:
    raise ValueError('Unexpected tuned action projection')
  return result


def bind(adapter):
  """Bind before first graph replay. Cached JIT buffers resolve through model.weights by name."""
  import numpy as np
  from tinygrad import dtypes
  from openpilot.selfdrive.alpamayo.selected.transport import download, upload

  def read(tensor):
    if tensor.shape != (2, 512) or tensor.dtype != dtypes.bfloat16:
      raise ValueError('Unexpected Alpamayo action projection layout')
    values = np.asarray(download(tensor.float()), dtype='<f4')
    return (values.view('<u4') >> 16).astype('<u2').tobytes()

  manifest = adapter.manifest
  if (manifest['arch'] != 'gfx1200' or manifest['fp8_weights_sha256'] != BASE or manifest['diffusion_steps'] != 2
      or manifest['images'] != 10 or manifest['front_fov_degrees'] != [120, 30]):
    raise ValueError('Incompatible C4 Alpamayo runtime')
  weights = adapter.runtime.model.weights
  raw = projection(read(weights[WEIGHT]), payload())
  values = (np.frombuffer(raw, dtype='<u2').astype('<u4') << 16).view('<f4').reshape(2, 512)
  candidate = upload(values, dtypes.bfloat16)
  if read(candidate) != raw:
    raise ValueError('Alpamayo C4 GPU projection readback mismatch')
  weights[WEIGHT] = candidate
  manifest.update(selection_id=sunny.EDGE_C4, projection_sha256=TUNED)
