"""Optional native CAN loops, selected once when the process starts."""
import os

pack = raw_values = update = hkg_can_fd_checksum = None
if os.environ.get("CARROT_NATIVE_CPU", "1") != "0":
  try:
    from ._can_native import pack as pack, raw_values as raw_values, update as update, hkg_can_fd_checksum as hkg_can_fd_checksum
  except ImportError:
    pass

BACKEND = "cython" if pack is not None else "python"
