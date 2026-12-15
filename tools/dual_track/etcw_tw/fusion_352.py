"""Offline-only paired evaluation of the Fusion TW v2 row with the aligned dual-camera 352 encoder."""
import argparse
import io
import json
from pathlib import Path
import tempfile

import numpy as np

from . import distill, fusion_tw_v2, native_view, scenes

SPATIAL = 'd60a49e5295b386f0a3fd781f451babbaa727dff84bfc6cd120f9bcbe5c9547d'


def build_pair(onnx, row, spatial, folder):
  native_view.desktop()
  import onnx as ox
  weights = np.load(io.BytesIO(fusion_tw_v2.verified(spatial.read_bytes(), SPATIAL)), allow_pickle=False)
  graph = fusion_tw_v2.candidate(row, onnx)
  base, expanded = folder/'fusion256.onnx', folder/'fusion352.onnx'
  with base.open('xb') as stream:
    stream.write(graph)
  net = ox.load_model_from_string(graph)
  del graph
  native_view.add_spatial(net, weights, before_norm=False, aligned=True)
  for prop in net.metadata_props:
    if prop.key == 'model_checkpoint':
      prop.value += '-offline-aligned352'
  with expanded.open('xb') as stream:
    stream.write(net.SerializeToString())
  return base, expanded


def metrics(actions, truth):
  if (actions.shape != (scenes.COUNT, 2, 2) or truth.shape != (scenes.COUNT,) or
      not np.isfinite(actions).all() or not np.isfinite(truth).all()):
    raise ValueError('invalid paired outputs')
  lateral, longitudinal = actions[:, :, 0], actions[:, :, 1]
  error = np.abs(longitudinal - truth[:, None])
  return {'mae': error.mean(0).tolist(), 'peak': error.max(0).tolist(),
          'lat_delta': float(np.abs(lateral[:, 1] - lateral[:, 0]).mean()),
          'lat_peak_step': np.abs(np.diff(lateral, axis=0)).max(0).tolist(),
          'long_peak_step': np.abs(np.diff(longitudinal, axis=0)).max(0).tolist()}


def compare(models, segment, route, first):
  log = segment/'rlog.zst'
  delay = scenes.vehicle_long_time(scenes.events(log))
  labels = scenes.references(log)
  for model in models:
    model.set_long_time(delay)
    model.reset(1)
  actions, truth = [], []
  previous = None
  for i, size, pair, road, wide in native_view.video(segment, route, first):
    if i == 0 or previous != pair[2]:
      previous = pair[2]
      warps = [native_view.sampling(size, previous, full, True) for full in (False, True)]
    outputs = [model.predict(0, warp(road, wide), False)[0] for model, warp in zip(models, warps, strict=True)]
    if i >= scenes.WARMUP:
      actions.append([out[distill.SLICES['action']][:2] for out in outputs])
      truth.append(scenes.target(labels, pair[7], delay))
  return metrics(np.asarray(actions, dtype=float), np.asarray(truth))


def main():
  native_view.desktop()
  parser = argparse.ArgumentParser(description=__doc__)
  for key in ('onnx', 'row', 'spatial', 'dataset', 'panel', 'output'):
    parser.add_argument('--'+key, type=Path, required=True)
  parser.add_argument('--runtime', type=Path, help='also cross-compile both graphs without GPU execution')
  args = parser.parse_args()
  clips = scenes.panel(args.dataset, json.loads(args.panel.read_text(encoding='utf8')))
  results = {kind: [] for kind in scenes.SCENES}
  report = {'order': ['Fusion TW v2 256', 'Fusion TW v2 aligned 352'], 'hardware_inference': False,
            'driving_validated': False, 'lateral_reference': 'baseline only', 'results': results}
  with tempfile.TemporaryDirectory() as private:
    paths = build_pair(args.onnx, args.row, args.spatial, Path(private))
    models = [distill.Probe(path) for path in paths]
    for segment, route, kind, split, first in clips:
      if split == 'validation':
        record = compare(models, segment, route, first)
        print(kind, record, flush=True)
        results[kind].append(record)
    del models
    if not all(results.values()):
      raise ValueError('missing validation group')
    if args.runtime:
      import subprocess
      import sys
      # Each compiler run needs a fresh tinygrad backend.
      script = ('from tools.dual_track.etcw_tw.cross_check import compile_graph; import json,sys; from pathlib import Path; ' +
                'print(json.dumps(compile_graph(Path(sys.argv[1]),Path(sys.argv[2]),aligned=bool(int(sys.argv[3])))))')
      report['compilation'] = [json.loads(subprocess.check_output([sys.executable, '-c', script, path, args.runtime, str(i)]))
                               for i, path in enumerate(paths)]
  with args.output.open('x') as stream:
    json.dump(report, stream, indent=2, allow_nan=False)


if __name__ == '__main__':
  main()
