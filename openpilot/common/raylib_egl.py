"""Check the loaded device renderer without opening a window or claiming DRM."""


def check_backend() -> None:
  import ctypes
  import raylib

  # Both the CPU-only and EGL wheels can report the same raylib.__version__.
  # Probe the extension's dependencies, not the system libEGL installed beside it.
  backend = ctypes.CDLL(raylib._cffi.__file__)
  for symbol in ("eglCreateContext", "eglGetCurrentDisplay", "glBindTexture"):
    if not hasattr(backend, symbol):
      raise RuntimeError(f"Raylib backend lacks {symbol}; the camera UI requires EGL and GLES")
