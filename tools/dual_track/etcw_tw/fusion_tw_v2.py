"""Portable ETCW Dual Fusion TW v2 desktop replay. No real-time inputs, publishers, or on-disk model changes."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import urllib.request

import numpy as np

BASE = '613f7910e59f3053c98a8656da8fe65b0a82d203f744e9926f2033b31c662d4a'
ROW = '996bb921744a97b85ab19b9fa3bf40dcff04447c9ff66f3a633111a0106529b7'
CANDIDATE = '060457f8e9b8703eda748911d90d1be4d2079e7ca83bb04a589ef0a8c201bf79'
SOURCE = ('https://huggingface.co/datasets/sunnypilot/sunnypilot_models_v1/resolve/' +
          'e0530d6d123cee62fa08775c698620ba8a72acc3/models/onnx/ETCW%20Driving%20%28November%2021%2C%202026%29/big_driving_supercombo.onnx')
HEAD = 'model.on_policy.residual_hydra.final_layer.residual_action.weight'
IMAGE = (2, 6, 128, 256)
HERE = Path(__file__).resolve().parent


def desktop():
  if Path('/TICI').exists() or Path('/AGNOS').exists():
    raise RuntimeError('desktop replay only')


def verified(data, digest):
  if hashlib.sha256(data).hexdigest() != digest:
    raise ValueError('checksum mismatch')
  return data


def checkpoint(path):
  if path is None:
    path = HERE / 'etcw-56320.onnx'
    if not path.exists():
      print('Downloading verified ETCW base (734 MiB)...', flush=True, file=sys.stderr)
      with tempfile.TemporaryDirectory(dir=HERE) as tmp:
        partial = Path(tmp) / 'download'
        with urllib.request.urlopen(SOURCE, timeout=90) as response, partial.open('xb') as stream:
          while block := response.read(1024**2):
            if stream.tell() + len(block) > 768748828:
              raise ValueError('oversized ETCW checkpoint')
            stream.write(block)
        verified(partial.read_bytes(), BASE)
        path.hardlink_to(partial)
  return verified(path.read_bytes(), BASE)


def candidate(row_path, base_path):
  desktop()
  with row_path.open('rb') as stream:
    row = np.load(io.BytesIO(verified(stream.read(1153), ROW)), allow_pickle=False)
  import onnx
  graph = onnx.load_model_from_string(checkpoint(base_path))
  head, = (w for w in graph.graph.initializer if w.name == HEAD)
  weights = onnx.numpy_helper.to_array(head).copy()
  weights[1] = row
  head.CopyFrom(onnx.numpy_helper.from_array(weights, name=HEAD))
  # Match the exact prototype metadata used by the second training run.
  for prop in graph.metadata_props:
    if prop.key == 'model_checkpoint':
      prop.value += '-offline-fusion-tw-v1-cheddar-kronos'
  return verified(graph.SerializeToString(), CANDIDATE)


def frames(path):
  if path is None:
    return np.full((1, *IMAGE), 128, np.uint8)
  images = np.load(path, mmap_mode='r', allow_pickle=False)
  if images.shape != (172, *IMAGE) or images.dtype != np.uint8:
    raise ValueError('expected a 172-frame packed Dual window')
  return images


def replay(graph, images, horizon, cuda):
  desktop()
  import onnxruntime as ort
  provider = 'CUDAExecutionProvider' if cuda else 'CPUExecutionProvider'
  if provider not in ort.get_available_providers():
    raise RuntimeError(f'{provider} unavailable')
  options = ort.SessionOptions()
  options.intra_op_num_threads = 2
  options.log_severity_level = 3
  session = ort.InferenceSession(graph, sess_options=options, providers=[provider])
  session.disable_fallback()
  if session.get_providers()[0] != provider:
    raise RuntimeError('unexpected backend')
  inputs = {'desire': np.zeros(8, np.float32), 'traffic_convention': np.array([[1., 0.]], np.float32),
            'action_t': np.array([[.3, horizon]], np.float32)}
  for spec in session.get_inputs():
    if spec.name.startswith('state_'):
      inputs[spec.name] = np.zeros(spec.shape, np.uint8 if spec.name == 'state_img_q' else np.float32)
  names = [v.name for v in session.get_outputs()]
  result = []
  for image in images:
    values = dict(zip(names, session.run(names, dict(inputs, new_img=image)), strict=True))
    out = values.pop('outputs')
    if out.shape != (1, 18452) or not np.isfinite(out).all():
      raise ValueError('invalid output')
    inputs.update({name.removeprefix('next_'): v for name, v in values.items()})
    result.append(float(out[0, 2063]))
  return result[132:]


def main():
  desktop()
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--base', type=Path, help='verified ETCW ONNX, downloaded automatically if omitted')
  parser.add_argument('--row', type=Path, default=HERE / 'offline-row.npy')
  parser.add_argument('--frames', type=Path, help='packed Dual .npy, default is a synthetic smoke test')
  parser.add_argument('--horizon', type=float, help='action_t longitudinal seconds from the recorded segment')
  parser.add_argument('--cuda', action='store_true')
  args = parser.parse_args()
  if args.frames and (args.horizon is None or not np.isfinite(args.horizon) or args.horizon <= 0):
    parser.error('recorded frames require a positive finite --horizon')
  images = frames(args.frames)
  values = replay(candidate(args.row, args.base), images, args.horizon if args.frames else .875, args.cuda)
  print(json.dumps({'model': 'Fusion TW v2', 'desktop_only': True, 'inference_ok': True, 'smoke_test': args.frames is None,
                    'frames': len(images), 'acceleration_m_s2': values}, allow_nan=False))


if __name__ == '__main__':
  main()
