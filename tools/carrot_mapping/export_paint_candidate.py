"""Quantize the trained static paint graph and compare real held-out RLMD predictions on the host CPU."""

import argparse
import hashlib
import json
from pathlib import Path
import time

import numpy as np
import onnx
import onnxruntime as ort
from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static

from .prepare_paint_candidate import LABELS

MEAN = np.array([123.675, 116.28, 103.53], np.float32)
SCALE = np.array([1 / 58.395, 1 / 57.12, 1 / 57.375], np.float32)


def input_tensor(rgb):
  return np.ascontiguousarray(((rgb.astype(np.float32) - MEAN) * SCALE).transpose(2, 0, 1)[None])


def digest(path):
  return hashlib.sha256(path.read_bytes()).hexdigest()


class Calibrator(CalibrationDataReader):
  def __init__(self, samples):
    self.samples = samples
    self.rewind()

  def rewind(self):
    self.items = iter(self.samples)

  def get_next(self):
    v = next(self.items, None)
    return None if v is None else {'image': v}


def ratio(a, b):
  return round(float(a / b), 6) if b else None


def summarize(cm):
  # Last column is unknown; true target 255 never reaches this confusion table.
  out = {}
  for i, name in enumerate(LABELS):
    tp = cm[i, i]
    pred = cm[:, i].sum()
    ref = cm[i].sum()
    out[name] = {
      'true_pixels': int(ref),
      'pred_pixels': int(pred),
      'intersect': int(tp),
      'precision': ratio(tp, pred),
      'recall': ratio(tp, ref),
      'iou': ratio(tp, pred + ref - tp),
    }
  return out


def metrics(model_path, rows, area, raw_dir=None):
  if raw_dir is None:
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.inter_op_num_threads = 1
    session = ort.InferenceSession(str(model_path), opts, providers=['CPUExecutionProvider'])
    (inp,) = session.get_inputs()
    (out,) = session.get_outputs()
    assert (inp.name, inp.shape) == ('image', [1, 3, 256, 512]) and (out.name, out.shape) == ('paint_logits', [1, 7, 128, 256])
  else:
    names = (raw_dir.parent / 'input_list.txt').read_text().splitlines()
    if names != ['val-' + r['stem'] + '.raw' for r in rows]:
      raise ValueError('DLC output order differs from held-out split')
  cm = np.zeros((7, 8), np.int64)
  accepted_cm = np.zeros_like(cm)
  t = []
  detail = {k: [0, 0] for k in (1, 2, 3, 7, 8, 9, 16)}
  for j, r in enumerate(rows):
    with np.load(area / r['data']) as row:
      x = input_tensor(row['image'])
      target = row['target']
      source = row['source_ids']
    if raw_dir is None:
      if not t:
        session.run(None, {inp.name: x})
      start = time.perf_counter_ns()
      logits = session.run(None, {inp.name: x})[0][0]
      t.append((time.perf_counter_ns() - start) / 1e6)
    else:
      logits = np.fromfile(raw_dir / f'Result_{j}' / 'paint_logits.raw', np.float32).reshape(128, 256, 7).transpose(2, 0, 1)
    if not np.isfinite(logits).all():
      raise ValueError('non-finite mask logits')
    pred = logits.argmax(0)
    confidence = 1 / np.exp(logits - logits.max(0)).sum(0)
    valid = target != 255
    idx = target[valid].astype(np.int64) * 8
    cm += np.bincount(idx + pred[valid], minlength=56).reshape(7, 8)
    accepted = np.where(confidence >= 0.6, pred, 7)
    accepted_cm += np.bincount(idx + accepted[valid], minlength=56).reshape(7, 8)
    for src in detail:
      eligible = valid & (source == src) & (target != 4)
      detail[src][0] += int((eligible & (pred == target)).sum())
      detail[src][1] += int(eligible.sum())
  return {
    'sha256': digest(model_path),
    'bytes': model_path.stat().st_size,
    'precision_at_argmax': summarize(cm),
    'at_min_confidence_060': summarize(accepted_cm),
    'fraction_unknown_at_060': ratio(accepted_cm[:, -1].sum(), accepted_cm.sum()),
    'foreground_mean_iou': float(np.mean([v['iou'] for n, v in summarize(cm).items() if n != 'background' and v['iou'] is not None])),
    'source_subclass_recall': {str(k): {'correct': a, 'pixels': b, 'recall': ratio(a, b)} for k, (a, b) in detail.items()},
    'cpu_run_ms': {'median': round(float(np.median(t)), 3), 'p95': round(float(np.percentile(t, 95)), 3)} if t else None,
    'confusion': cm.tolist(),
    'accepted_or_unknown_confusion': accepted_cm.tolist(),
  }


def main():
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument('cache', type=Path)
  p.add_argument('output', type=Path)
  p.add_argument('--dlc-audit', type=Path, help='Score existing vendor CPU raw outputs from artifacts/ and validation-paint/, then exit')
  p.add_argument('--dlc-model-dir', type=Path, help='Explicit vendor DLC directory within a separately named audit')
  args = p.parse_args()
  manifest = json.loads((args.cache / 'manifest.json').read_text())
  if args.dlc_audit:
    src = args.dlc_audit / 'validation-paint'
    results = {'source': 'QAIRT snpe-net-run on workstation CPU with raw NHWC float readback', 'samples': len(manifest['validation']), 'labels': LABELS}
    for k in ('fp32', 'int8'):
      model_dir = args.dlc_model_dir or args.dlc_audit / 'artifacts'
      results[k] = metrics(model_dir / f'paint-{k}.dlc', manifest['validation'], args.cache, src / k)
      print(k, results[k]['foreground_mean_iou'], {n: v['iou'] for n, v in results[k]['precision_at_argmax'].items()})
    (args.output / 'dlc-validation.json').write_text(json.dumps(results, indent=2), encoding='utf-8')
    return
  fp = args.output / 'paint-fp32.onnx'
  quant = args.output / 'paint-int8.onnx'
  session_rows = sorted(manifest['calibration'], key=lambda r: hashlib.sha256(r['data'].encode()).hexdigest())[:32]
  if not session_rows:
    raise ValueError('no calibration inputs')
  samples = []
  files = []
  raw = args.output / 'calibration'
  raw.mkdir(exist_ok=True)
  for row in session_rows:
    with np.load(args.cache / row['data']) as example:
      x = input_tensor(example['image'])
    samples.append(x)
    f = raw / (row['stem'] + '.raw')
    x.transpose(0, 2, 3, 1).tofile(f)  # SNPE float arrays NHWC. ORT calibration above uses NCHW.
    files.append({'raw': f.name, 'source_stem': row['stem'], 'source_split': 'train, held out for calibration', 'sha256': digest(f)})
  (raw / 'manifest.json').write_text(json.dumps(files, indent=2))
  (raw / 'inputs.txt').write_text(''.join('image:=' + f['raw'] + '\n' for f in files))
  # Quantize convolution kernels plus their activations. Keep float graph for conversion by the vendor tool.
  quantize_static(
    onnx.load(fp),
    str(quant),
    Calibrator(samples),
    per_channel=True,
    quant_format=QuantFormat.QDQ,
    activation_type=QuantType.QUInt8,
    weight_type=QuantType.QInt8,
    op_types_to_quantize=['Conv'],
  )
  graph = onnx.load(str(quant))
  onnx.checker.check_model(graph)
  counts = {k: sum(n.op_type == k for n in graph.graph.node) for k in ('Conv', 'QuantizeLinear', 'DequantizeLinear')}
  if not all(counts.values()):
    raise RuntimeError('missing ONNX quantized operators')
  rows = manifest['validation']
  result = {
    'validation_files': len(rows),
    'validation_with_verified_curb': sum(r['pixel_counts'][4] > 0 for r in rows),
    'model': 'truncated MobileNetV2 (ImageNet encoder stages 0..13) and three depthwise skip decoder blocks',
    'labels': LABELS,
    'source_map': {
      '0': 'BG/other nonrequested annotations',
      '1': 'RLMD 8',
      '2': 'RLMD 7',
      '3': 'RLMD 9',
      '4': 'manually verified painted curb pixels only; unverified single red/yellow ignored',
      '5': 'RLMD 1/16 paint only (box-junction and channelizing)',
      '6': 'RLMD 2/3 combined crosswalk / stop-line group',
    },
    'calibration_samples': len(samples),
    'calibration_input_layout': 'raw NHWC float32 1x256x512x3; ONNX NCHW',
    'calibration_policy': 'training-subset frames reserved exclusively for range calibration, no validation frames',
    'onnxruntime': ort.__version__,
    'quantization': 'QDQ unsigned 8-bit activations / signed 8-bit per-channel convolution weights',
    'quantization_nodes': counts,
    'scoring': 'Held-out lower-half crops, 256x128 nearest-resampled targets, ignore 255. Curb annotation is incomplete. Vehicle generalization is unverified.',
    'timings': 'workstation CPUExecutionProvider, four intra-op threads, fixed NCHW input; excludes pre/postprocessing',
    'fp32': metrics(fp, rows, args.cache),
    'int8': metrics(quant, rows, args.cache),
  }
  (args.output / 'validation.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
  contract = {
    'labels': LABELS,
    'roi': [0, 0.5, 1, 1],
    'resize': 'stretch',
    'color': 'RGB',
    'mean': MEAN.tolist(),
    'scale': SCALE.tolist(),
    'input_layout': 'NCHW',
    'input_name': 'image',
    'input_shape': [1, 3, 256, 512],
    'output_name': 'paint_logits',
    'output_layout': 'NCHW',
    'output_shape': [1, 7, 128, 256],
    'mask_size': [256, 128],
    'threshold': 0.6,
    'encoding': 'logits',
    'onnx_fp32_sha256': digest(fp),
    'onnx_int8_sha256': digest(quant),
  }
  (args.output / 'onnx-contract.json').write_text(json.dumps(contract, indent=2))
  for k in ('fp32', 'int8'):
    x = result[k]
    print(
      k,
      'MiB',
      x['bytes'] / 1048576,
      'mIoU',
      x['foreground_mean_iou'],
      {n: v['iou'] for n, v in x['precision_at_argmax'].items()},
      'CPU ms',
      x['cpu_run_ms'],
      flush=True,
    )


if __name__ == '__main__':
  main()
