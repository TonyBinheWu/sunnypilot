"""Reproduce the desktop lat2v-3 precision candidate. Never edit the installed model or its self-check."""
import argparse
import hashlib
from pathlib import Path

import numpy as np

SOURCE = '346bbacddbf466d11821a3c315871ab4b5a62b78791f06690a0f4506705027b2'
CANDIDATE = '94308ffdee00b70e895746592c00e0c93a1d5d9e75334b0a53d292e3c9065d65'
OUTPUTS = {
  'outputs': ((1, 18452), np.float32),
  'next_state_img_q': ((2, 5, 6, 128, 256), np.uint8),
  'next_state_desire_q': ((132, 1, 8), np.float32),
  'next_state_feat_q': ((128, 1, 16384), np.float32),
}


def compare(reference, actual):
  """Check the complete output packet, including history, at the existing native tolerance."""
  if tuple(actual) != tuple(OUTPUTS) or tuple(reference) != tuple(OUTPUTS):
    raise ValueError('unexpected ETCW output order')
  peaks = {}
  for name, (shape, dtype) in OUTPUTS.items():
    x, y = reference[name], actual[name]
    if any(a.shape != shape or a.dtype != dtype or not np.isfinite(a).all() for a in (x, y)):
      raise ValueError(f'invalid {name}')
    if dtype == np.uint8:
      if not np.array_equal(x, y):
        raise ValueError('image history mismatch')
      peaks[name] = 0.
    else:
      if not np.allclose(y, x, rtol=.001, atol=.001):
        raise ValueError(f'{name} outside native tolerance')
      peaks[name] = float(np.abs(x - y).max())
  return peaks


def build(source: Path, dest: Path):
  from openpilot.common.device_inference import PHYSICAL
  if PHYSICAL:
    raise RuntimeError('precision conversion is desktop only')
  import onnx
  from onnx import TensorProto as T
  with source.open('rb') as f:
    if hashlib.file_digest(f, 'sha256').hexdigest() != SOURCE:
      raise ValueError('expected the frozen lat2v-3 R3 graph')
    f.seek(0)
    model = onnx.load_model_from_string(f.read())
  graph = model.graph
  # Keep the original stored coefficients bit for bit. Promote both the graph's
  # explicit input casts and each half initializer before the first consumer.
  for entry in graph.value_info:
    if entry.type.tensor_type.elem_type == T.FLOAT16:
      entry.type.tensor_type.elem_type = T.FLOAT
  for node in graph.node:
    if node.op_type == 'Cast':
      for attr in node.attribute:
        if attr.name == 'to' and attr.i == T.FLOAT16:
          attr.i = T.FLOAT
  casts = []
  for weight in graph.initializer:
    if weight.data_type == T.FLOAT16:
      name = weight.name
      weight.name += '_stored_f16'
      casts.append(onnx.helper.make_node('Cast', [weight.name], [name], name=f'expand_{len(casts)}', to=T.FLOAT))
  for node in reversed(casts):
    graph.node.insert(0, node)
  for item in model.metadata_props:
    if item.key == 'model_checkpoint':
      item.value += '-fp32compute'
  onnx.checker.check_model(model)
  data = model.SerializeToString()
  if hashlib.sha256(data).hexdigest() != CANDIDATE:
    raise ValueError('unrecognized precision artifact')
  with dest.open('xb') as f:
    f.write(data)


def cuda_session(path: Path):
  """Configure the matching desktop reference without changing other ORT callers."""
  with path.open('rb') as f:
    if hashlib.file_digest(f, 'sha256').hexdigest() != CANDIDATE:
      raise ValueError('incorrect lat2v-3 precision graph')
  import onnxruntime as ort
  opts = ort.SessionOptions()
  opts.intra_op_num_threads = 2
  opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_DISABLE_ALL
  provider = ('CUDAExecutionProvider', {'use_tf32': '0', 'cudnn_conv_algo_search': 'HEURISTIC'})
  session = ort.InferenceSession(str(path), sess_options=opts, providers=[provider])
  session.disable_fallback()
  if session.get_providers()[0] != provider[0]:
    raise RuntimeError('CUDA reference unavailable')
  return session


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('source', type=Path)
  parser.add_argument('dest', type=Path)
  args = parser.parse_args()
  build(args.source, args.dest)
