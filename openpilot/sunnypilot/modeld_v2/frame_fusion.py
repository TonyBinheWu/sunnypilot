"""
Copyright (c) 2021-, Haibin Wen, sunnypilot, and a number of other contributors.

This file is part of sunnypilot and is licensed under the MIT License.
See the LICENSE.md file in the root directory for more details.
"""
import bisect
import itertools
import math
from functools import partial

from openpilot.common.sunny_models import warp_directory
from openpilot.sunnypilot.modeld_v2.helpers import _dtype, read_parts

SPLIT_FRAMES = ("big_frame", "frame")


def pack_layout(shapes: dict[str, tuple], frame_size: int) -> tuple[dict[str, int], int]:
  offsets, offset = {}, 0
  for name, shape in ({"tfm": (2, 3, 3)} | shapes).items():
    offsets[name], offset = offset, offset + -(-math.prod(shape) * (1 if name == "light_img" else 4) // 128) * 128
  return offsets | {"frames": offset}, offset + 2 * frame_size


class _Blobs:  # the model's and the warp's blobs as one address space, for a part whose ranges span both files
  def __init__(self, *blobs):
    self.blobs, self.starts = blobs, list(itertools.accumulate([0] + [len(blob) for blob in blobs[:-1]]))

  def __getitem__(self, span: slice):
    index = bisect.bisect_right(self.starts, span.start) - 1
    return self.blobs[index][span.start - self.starts[index]:span.stop - self.starts[index]]


def fused_with_warp(cam_w: int, cam_h: int, chestnut: bool):  # load_model's extend: a native model runs upload, warp and model as one submit
  return partial(frame_part, f"{warp_directory()}/{'big_' if chestnut else ''}driving_warp_{cam_w}x{cam_h}_tinygrad.pkl")


def frame_part(warp_path: str | None, parts: dict, extras: dict) -> dict:
  if "input_specs" not in extras:  # a legacy model warps in its own parts
    return {}
  model, model_blob = parts["run"]
  if warp_path is None:
    # Full View TW already sampled both NV12 cameras. Keep a single USB submission,
    # pointing new_img directly into the compact upload instead of warping twice.
    import numpy as np
    from openpilot.sunnypilot.modeld_v2.foveation import SHAPE
    from openpilot.sunnypilot.modeld_v2.tw_view import IMAGE_SHAPE
    foveated = extras['metadata']['metadata'].get('view') == 'foveated'
    shape, dtype, device = extras['input_specs']['new_img']
    if shape != (SHAPE if foveated else IMAGE_SHAPE) or np.dtype(dtype) != np.uint8 or device not in ('AMD', 'QCOM'):
      raise ValueError('invalid sampled image contract')
    if 'light_img' in extras['input_specs']:
      dimensions, dtype, dev = extras['input_specs']['light_img']
      if dimensions != (1, *IMAGE_SHAPE[1:]) or np.dtype(dtype) != np.uint8 or dev != device:
        raise ValueError('invalid light image contract')
    warp, warp_blob = {"inputs": [], "buffers": [], "calls": []}, b""
    frame_size = math.prod(shape) // 2
  else:
    warp, warp_blob = read_parts(warp_path)[0]["run"]
    frame_size = next((s["numel"] // 2 for s in warp["inputs"] if s["name"] == "input_frame"), None)
  states = sorted(name for name in extras["input_specs"] if f"next_{name}" in extras["metadata"]["output_shapes"])
  host = {name: shape for name, (shape, _, _) in extras["input_specs"].items() if name not in states and name != "new_img"}
  frame_specs = {s["name"]: s for s in warp["inputs"] if s["name"] in SPLIT_FRAMES}
  if not frame_specs and frame_size is None:
    raise ValueError("missing camera input")
  offsets, packed = pack_layout(host, 0 if frame_specs else frame_size)
  shift, upload, u8 = len(model_blob), len(model["buffers"]) + len(warp["buffers"]), repr(_dtype("dtypes.uint8"))

  def view(name: str, nbytes: int, dtype: str) -> dict:
    return {"buffer": upload, "offset": offsets[name], "nbytes": nbytes, "dtype": dtype}
  outputs = sorted(s["slot"] for s in model["inputs"] if s["name"] is None)
  names = sorted(["host", *states, *frame_specs])
  slots = {s["slot"]: names.index(s["name"]) for s in model["inputs"] if s["name"] in states} | \
          {slot: len(names) + i for i, slot in enumerate(outputs)}
  if warp_path is None:
    image = view("frames", frame_size * 2, u8)
  else:
    returned = warp["returns"]["tensors"][0]
    image = {k: v for k, v in returned.items() if k != "shape"} | {"buffer": returned["buffer"] + len(model["buffers"])}
  model_inputs = {s["slot"]: {"input": slots[s["slot"]]} if s["slot"] in slots else
                  image if s["name"] == "new_img" else
                  view(s["name"], s["numel"] * _dtype(s["dtype"]).itemsize, s["dtype"]) for s in model["inputs"]}
  warp_inputs = {s["slot"]: {"input": names.index(s["name"])} if s["name"] in frame_specs else
                 view("frames" if s["name"] == "input_frame" else "tfm", s["numel"] * _dtype(s["dtype"]).itemsize, s["dtype"]) for s in warp["inputs"]}

  def remap(calls: list, inputs: dict, buffers: int, lib: int) -> list:
    return [call | ({"lib": [call["lib"][0] + lib, call["lib"][1] + lib]} if "lib" in call else {}) |
            {"args": [dict(inputs[a["input"]]) if "input" in a else a | {"buffer": a["buffer"] + buffers} for a in call["args"]]} for call in calls]
  header = {"input_names": names, "returns": {"kind": "NoneType", "tensors": []}, "check": None,
            "inputs": [{"slot": names.index("host"), "name": "host", "dtype": u8, "numel": packed, "device": "NPY"}] +
                      [s | {"slot": slots[s["slot"]]} for s in model["inputs"] if s["slot"] in slots] +
                      [s | {"slot": names.index(name)} for name, s in frame_specs.items()],
            "buffers": model["buffers"] + [b | ({"init": [b["init"][0] + shift, b["init"][1] + shift]} if "init" in b else {}) for b in warp["buffers"]] +
                       [{"nbytes": packed, "device": model["inputs"][0]["device"], "dtype": u8}],
            "calls": [{"kind": "copy", "args": [{"buffer": upload, "offset": 0, "nbytes": packed, "dtype": u8}, {"input": names.index("host")}]}] +
                     remap(warp["calls"], warp_inputs, len(model["buffers"]), shift) + remap(model["calls"], model_inputs, 0, 0)}
  if warp_path is None:
    # Retain the original checkpoint self-test after replacing the per-frame
    # inputs by one host upload. State inputs and all expected outputs stay intact.
    check = model["check"]
    sample = bytearray(packed)
    preserved = []
    required = {*host, "new_img"}
    for path, spec, device in check["inputs"]:
      name = path[0]
      if name in required:
        required.remove(name)
        offset = offsets["frames" if name == "new_img" else name]
        payload = model_blob[slice(*spec["data"])]
        memoryview(sample)[offset:offset+len(payload)] = payload
      else:
        preserved.append((path, spec, device))
    if required or check["output_container"] != "output_buffers" or len(check["outputs"]) != len(outputs):
      raise ValueError("incomplete ETCW reference packet")
    warp_blob = memoryview(sample)
    reference = {"data": [shift, shift + packed], "dtype": "|u1", "shape": [packed]}
    header["check"] = {**check, "inputs": [(["host"], reference, "NPY"), *preserved]}
  return {"run": (header, _Blobs(model_blob, warp_blob))}  # replaces the model's run: one set of buffers, no separate warp
