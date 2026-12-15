"""Compile a Dual desktop candidate for gfx1200 without attaching to hardware or running inference."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile

import numpy as np

from openpilot.common.sunny_models import RUNTIME_REF
from . import native_view as nv


def compile_graph(path, runtime, *, aligned=True):
  nv.desktop()
  runtime = runtime.resolve()
  if runtime.name != RUNTIME_REF or 'tinygrad' in sys.modules or not (runtime/'tinygrad/__init__.py').is_file():
    raise RuntimeError('use a fresh process and the installed catalog runtime')
  os.environ['DEV'] = 'CPU:LLVM;NULL:AMDLLVM:gfx1200'
  sys.path.insert(0, str(runtime))
  from tinygrad import Device, Tensor
  from tinygrad.engine.realize import lower_and_compile
  from tinygrad.nn.onnx import OnnxRunner
  from tinygrad.uop.ops import Ops
  if not Path(sys.modules['tinygrad'].__file__).resolve().is_relative_to(runtime):
    raise RuntimeError('wrong runtime')
  target = str(Device['NULL'].renderer.target)
  if target != 'NULL:AMDLLVM:gfx1200':
    raise RuntimeError('wrong compiler target')
  model = OnnxRunner(str(path))

  def trace(device):
    return model({k: Tensor.empty(*v.shape, dtype=v.dtype, device=device) for k, v in model.graph_inputs.items()})

  # Resolve shape constants on CPU first. NULL has no input data to read back.
  image = nv.SHAPE if aligned else (2, 6, 128, 256)
  if model.graph_inputs['new_img'].shape != image or model.graph_inputs['state_img_q'].shape != (2, 5, *image[1:]):
    raise ValueError('image and history mismatch')
  expected = {'outputs': (1, 18452), 'next_state_img_q': (2, 5, *image[1:]),
              'next_state_desire_q': (132, 1, 8), 'next_state_feat_q': (128, 1, 16384)}
  if {k: v.shape for k, v in trace('CPU').items()} != expected:
    raise ValueError('incompatible ETCW outputs')
  model.to('NULL')
  outputs = trace('NULL')
  if {k: v.shape for k, v in outputs.items()} != expected or any(v.device != 'NULL' for v in outputs.values()):
    raise ValueError('wrong target or output contract')
  head, *states = outputs.values()
  compiled = lower_and_compile(head.schedule_linear(*states))
  programs = [call.body.src[-1].arg for call in compiled.src if call.body.op is Ops.PROGRAM]
  if not programs or not all(isinstance(p, bytes) and p.startswith(b'\x7fELF') and b'gfx1200' in p for p in programs):
    raise ValueError(f'incomplete gfx1200 code generation ({len(programs)} programs)')
  with path.open('rb') as f:
    digest = hashlib.file_digest(f, 'sha256').hexdigest()
  return {'image': image, 'target': target, 'runtime': RUNTIME_REF, 'onnx_sha256': digest, 'programs': len(programs),
          'unique_binaries': len(set(programs)), 'hardware_inference': False, 'driving_validated': False}


def main():
  nv.desktop()
  parser = argparse.ArgumentParser(description=__doc__)
  for arg in ('onnx', 'row', 'runtime'):
    parser.add_argument('--'+arg, type=Path, required=True)
  mode = parser.add_mutually_exclusive_group(required=True)
  mode.add_argument('--spatial', type=Path, help='aligned 352-row spatial mapping')
  mode.add_argument('--distilled', action='store_true', help='256-row distilled reference')
  args = parser.parse_args()
  with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)/'candidate.onnx'
    weights = np.load(args.spatial, allow_pickle=False) if args.spatial else None
    nv.build(args.onnx, args.row, weights, path, not args.distilled, aligned=not args.distilled)
    print(json.dumps(compile_graph(path, args.runtime, aligned=not args.distilled), indent=2))


if __name__ == '__main__':
  main()
