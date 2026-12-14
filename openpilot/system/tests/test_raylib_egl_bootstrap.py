import ctypes
import hashlib
import sys
import tomllib
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from openpilot.common.basedir import BASEDIR
from openpilot.common.raylib_egl import check_backend


@pytest.mark.parametrize("missing", [None, "eglCreateContext", "eglGetCurrentDisplay", "glBindTexture"])
def test_check_actual_renderer(monkeypatch, missing):
  # AGNOS CPU and EGL builds report identical module versions.
  module = SimpleNamespace(__version__="6.0.0.2", _cffi=SimpleNamespace(__file__="/renderer.so"))
  monkeypatch.setitem(sys.modules, "raylib", module)
  symbols = ("eglCreateContext", "eglGetCurrentDisplay", "glBindTexture")

  def load(path):
    assert path == "/renderer.so"
    return SimpleNamespace(**{k: object() for k in symbols if k != missing})

  monkeypatch.setattr(ctypes, "CDLL", load)
  if missing:
    with pytest.raises(RuntimeError, match=missing):
      check_backend()
  else:
    check_backend()


def test_locked_device_renderer():
  root = Path(BASEDIR)
  wheel, = (root / "third_party/wheels").glob("comma_deps_raylib-*-*aarch64.whl")
  launcher = (root / "launch_chffrplus.sh").read_text(encoding="utf8")
  digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
  packages = tomllib.loads((root / "uv.lock").read_text(encoding="utf8"))["package"]
  assert any(w["url"].endswith("/" + wheel.name) and w["hash"] == "sha256:" + digest
             for p in packages for w in p.get("wheels", []))
  assert wheel.name in launcher and digest in launcher
  with zipfile.ZipFile(wheel) as z:
    extension, = (f for f in z.namelist() if f.endswith("/raylib/_raylib_cffi_comma.abi3.so"))
    image = z.read(extension)
    assert b"libEGL.so.1" in image and b"libGLESv2.so.2" in image
