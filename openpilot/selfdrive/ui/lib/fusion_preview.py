"""Parked CPU check for the published Fusion TW v2 longitudinal row. Never registers a driving model."""
import hashlib
import io
import urllib.request
import zipfile

from openpilot.common.model_download import copy_download

KEY = 'etcw-dual-fusion-tw-v2-preview'
URL = 'https://github.com/TonyBinheWu/sunnypilot/releases/download/fusion-tw-v2-replay.1/Fusion-TW-v2-replay.zip'
ARCHIVE = '984a7f43453060e38fd5b9c48fdd27ead96df88fc3be94240c86b0aac6abde3e'
ROW = '996bb921744a97b85ab19b9fa3bf40dcff04447c9ff66f3a633111a0106529b7'


def verify(blob):
  import numpy as np

  if hashlib.sha256(blob).hexdigest() != ARCHIVE:
    raise ValueError('incorrect release')
  # Never extract or execute the desktop runner. Only the pinned numeric array is read.
  with zipfile.ZipFile(io.BytesIO(blob)) as release:
    raw = release.read('offline-row.npy')
  if hashlib.sha256(raw).hexdigest() != ROW:
    raise ValueError('incorrect row')
  row = np.load(io.BytesIO(raw), allow_pickle=False)
  if row.shape != (512,) or row.dtype != np.float16 or not np.isfinite(row).all():
    raise ValueError('incorrect coefficients')
  # Four synthetic feature vectors, no camera input, history or vehicle data.
  vectors = np.random.Generator(np.random.PCG64(56320)).integers(-8, 9, (4, 512), dtype=np.int16).astype(np.float64) / 8
  expected = [0.019236013293266296, 0.022204428911209106, 0.03166927397251129, -0.021857663989067078]
  if not np.array_equal(vectors @ row, expected):
    raise ValueError('coefficient test failed')


def check(parked):
  if not parked():
    raise ValueError('offroad required')
  with urllib.request.urlopen(URL, timeout=12) as src, io.BytesIO() as dst:
    copy_download(src, dst, parked, 7597, 'Fusion TW v2', None, 7597)
    if not parked():
      raise ValueError('offroad required')
    verify(dst.getvalue())
