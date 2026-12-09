"""Print one display-only JSON result per on-time paint exposure, sampling the original rlog."""

import argparse
from bisect import bisect_right
from collections import defaultdict
import json
from pathlib import Path

from .hexagon_scene_frames import rlog_set_sha256
from .lane_surface import PaintMask, sample_lane_surface


def replay_surfaces(rows, events, folder, digest):
  targets = {}
  for row in rows:
    if row['task'] != 'paint' or row['status'] != 'ready':
      continue
    if row.get('rlog_set_sha256') != digest:
      raise ValueError('ready event belongs to different or unidentified rlogs')
    name = row['mask']
    if Path(name).name != name or name != f"paint-{row['source_frame_id']}.npz":
      raise ValueError('unexpected mask file name')
    key = row['camera'], row['source_frame_id']
    if key in targets:
      raise ValueError('duplicate ready exposure')
    targets[key] = row

  if not targets:
    return
  if len({row['recording'] for row in targets.values()}) != 1:
    raise ValueError('mixed recordings')
  cameras, models = defaultdict(list), defaultdict(list)
  history = {'deviceState': [], 'liveCalibration': []}
  for event in events:
    svc = event.which()
    if svc in history:
      history[svc].append(event)
    elif svc in ('roadCameraState', 'wideRoadCameraState'):
      key = 'road' if svc == 'roadCameraState' else 'wide', getattr(event, svc).frameId
      if key in targets:
        cameras[key].append(event)
    elif svc == 'modelV2':
      m = event.modelV2
      inputs = str(m.visionCameraInputs)
      for lens in ('road', 'wide'):
        key = lens, m.frameIdExtra if lens == 'wide' and inputs == 'roadWide' else m.frameId
        if inputs in (lens, 'roadWide') and key in targets:
          models[key].append(event)
  stamps = {}
  for svc, items in history.items():
    items.sort(key=lambda e: e.logMonoTime)
    stamps[svc] = [e.logMonoTime for e in items]

  for key, row in targets.items():
    path = folder / row['mask']
    mask = PaintMask.from_npz(path, row, expected_rlog_digest=digest)
    camera_candidates = cameras.get(key, [])
    model_candidates = models.get(key, [])
    exposure = mask.exposure
    if len(camera_candidates) != 1 or len(model_candidates) != 1:
      yield {
        'recording': exposure.recording,
        'lens': key[0],
        'frame_id': key[1],
        'eof_ns': exposure.eof_ns,
        'reason': 'missing_or_ambiguous_exposure',
        'lanes': [],
      }
      continue
    camera = camera_candidates[0]
    meta = []
    for svc in ('liveCalibration', 'deviceState'):
      i = bisect_right(stamps[svc], camera.logMonoTime) - 1
      meta.append(history[svc][i] if i >= 0 else None)
    report = sample_lane_surface(exposure, mask.geometry, model_candidates[0], camera, *meta, mask)
    for lane in report['lanes']:
      del lane['samples']
    yield report


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('results', type=Path, help='completed DSP replay directory with events.jsonl and paint NPZ files')
  parser.add_argument('--rlog', type=Path, nargs='+', required=True, help='same original segments, in export order')
  args = parser.parse_args()
  from openpilot.tools.lib.logreader import LogReader

  digest = rlog_set_sha256(args.rlog)
  events = (e for path in args.rlog for e in LogReader([str(path)]))
  with (args.results / 'events.jsonl').open(encoding='utf-8') as stream:
    for report in replay_surfaces((json.loads(line) for line in stream), events, args.results, digest):
      print(json.dumps(report, allow_nan=False))


if __name__ == '__main__':
  main()
