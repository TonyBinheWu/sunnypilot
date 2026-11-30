"""Shared camera input and output contract for the official YOLOX-Nano ONNX export."""
from pathlib import Path

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_yolox import INPUT, MODEL_SHA256, decode, output_grid

from .gpu_workstation import WorkstationGpuModel


def model_input(rgba):
  if len(rgba) != INPUT * INPUT * 4:
    raise ValueError("expected a letterboxed 416x416 RGBA frame")
  pixels = np.frombuffer(rgba, np.uint8).reshape(INPUT, INPUT, 4)
  return np.ascontiguousarray(pixels[:, :, 2::-1].transpose(2, 0, 1)[None], dtype=np.float32)


class WorkstationObjects(WorkstationGpuModel):
  def __init__(self, path: Path, profile_prefix: Path, adapter: int = 0):
    super().__init__(path, MODEL_SHA256, profile_prefix, adapter)
    self.grids, self.strides = output_grid()

  def detect(self, rgba):
    (raw,) = self.session.run(None, {"images": model_input(rgba)})
    self.verify_profile()
    return decode(raw, self.grids, self.strides)
