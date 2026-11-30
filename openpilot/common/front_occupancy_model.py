"""Pinned display-only FRONT occupancy model shared by the cache and native viewer."""
import hashlib
from pathlib import Path

NAME = 'formosa-front-occupancy-v1.onnx'
MODEL = Path('/data/media/0/carrot/models') / NAME
SIZE = 35_939_304
SHA256 = 'd477bac0f82ace6c8663b222d2c0c00987906a6939f545a5fdf60ef81138b787'


def verify_model(path, size=SIZE, digest=SHA256):
  if not path.is_file() or path.stat().st_size != size:
    return False
  with path.open('rb') as stream:
    return hashlib.file_digest(stream, 'sha256').hexdigest() == digest
