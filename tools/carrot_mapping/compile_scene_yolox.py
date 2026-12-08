"""Compile the native display graph for gfx1200 without opening or executing on a GPU."""
import hashlib
import json
from pathlib import Path
import tempfile
import time

import numpy as np


def main():
  from openpilot.selfdrive.ui.onroad.scene_chestnut import ROAD_THRESHOLD, SHAPE, TinyYolo, prepare_runtime
  with tempfile.TemporaryDirectory(prefix="scene-gfx1200-compile-") as temp:
    prepare_runtime(Path(temp), target="NULL:AMDLLVM:gfx1200")
    from tinygrad import Device, Tensor
    from tinygrad.renderer.llvmir import AMDLLVMRenderer
    dev = Device["NULL"]
    if type(dev.renderer) is not AMDLLVMRenderer or dev.renderer.target.arch != "gfx1200":
      raise ValueError("unexpected cross-compile target")
    programs = set()
    original = dev.runtime

    def record(name, blob, *args, **kwargs):
      if blob[:4] != b'\x7fELF' or int.from_bytes(blob[18:20], 'little') != 224:  # EM_AMDGPU
        raise ValueError(f"{name} did not compile to an AMD GPU ELF object")
      programs.add(hashlib.sha256(blob).hexdigest())
      return original(name, blob, *args, **kwargs)

    dev.runtime = record
    start = time.monotonic()
    graph = TinyYolo("NULL", ROAD_THRESHOLD)
    image = np.zeros(SHAPE, np.uint8)
    for _ in range(3):
      out = graph.run(Tensor(image, device="NULL").realize())
      if out.device != "NULL" or out.shape != (5040, 6):
        raise ValueError("unexpected output contract")
    if len(programs) < 2:
      raise ValueError("no detector graph compiled")
    print(json.dumps({"target": "gfx1200", "elf_programs": len(programs), "result_shape": out.shape,
                      "compile_seconds": round(time.monotonic() - start, 2), "hardware_executed": False}))


if __name__ == "__main__":
  main()
