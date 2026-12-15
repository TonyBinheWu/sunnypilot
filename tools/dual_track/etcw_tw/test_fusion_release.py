import hashlib
import os
from pathlib import Path

import numpy as np
import pytest

from . import fusion_tw_v2 as release


def test_release_guard_and_identity(monkeypatch, tmp_path):
  path = tmp_path/'untrusted.npy'
  path.write_bytes(b'malformed')
  with pytest.raises(ValueError, match='checksum'):
    release.candidate(path, None)
  with pytest.raises(ValueError, match='checksum'):
    release.checkpoint(path)
  monkeypatch.setattr(Path, 'exists', lambda p: str(p) == '/AGNOS')
  with pytest.raises(RuntimeError, match='desktop'):
    release.candidate(path, None)


def test_release_download_cache(monkeypatch, tmp_path):
  import io
  monkeypatch.setattr(release, 'HERE', tmp_path)
  monkeypatch.setattr(release, 'BASE', hashlib.sha256(b'test').hexdigest())
  monkeypatch.setattr(release.urllib.request, 'urlopen', lambda *a, **kw: io.BytesIO(b'incomplete'))
  with pytest.raises(ValueError, match='checksum'):
    release.checkpoint(None)
  assert not list(tmp_path.iterdir())
  monkeypatch.setattr(release.urllib.request, 'urlopen', lambda *a, **kw: io.BytesIO(b'test'))
  assert release.checkpoint(None) == b'test'
  monkeypatch.setattr(release.urllib.request, 'urlopen', None)
  assert release.checkpoint(None) == b'test'


def test_release_frames(tmp_path):
  assert release.frames(None).shape == (1, *release.IMAGE)
  path = tmp_path/'wrong.npy'
  np.save(path, np.zeros((1, *release.IMAGE), np.uint8))
  with pytest.raises(ValueError, match='172-frame'):
    release.frames(path)


@pytest.mark.skipif(not os.getenv('FUSION_V2_ROW') or not os.getenv('ETCW_ONNX'), reason='private release inputs')
def test_exact_candidate_graph():
  graph = release.candidate(Path(os.environ['FUSION_V2_ROW']), Path(os.environ['ETCW_ONNX']))
  assert hashlib.sha256(graph).hexdigest() == release.CANDIDATE
