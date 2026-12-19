"""Parked, offline RX 9060 qualification against a real paired C4 recording."""
from bisect import bisect_left, bisect_right
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import json
from pathlib import Path
from stat import S_ISREG
import sys
import time

import numpy as np

from openpilot.selfdrive.alpamayo.capture import SERVICES, state_value
from openpilot.selfdrive.alpamayo.frontend import (CAMERAS, FRAME_SLACK_NS, FRAME_TOLERANCE_NS, OFFSETS_NS, STATE_LIMITS, Frame,
                                                  Preparer, Selection, State, Unavailable, required)
from openpilot.selfdrive.alpamayo import install

# Keep the replay entirely local. Match encoded display indices to original camera EOF
# and frame ID before handing the images to the same calibration and input code as live.
VIDEO = {1: ('wideRoadEncodeIdx', 'wideRoadCameraState', 'ecamera.hevc'),
         6: ('roadEncodeIdx', 'roadCameraState', 'fcamera.hevc')}


def progress(stage, text, completed=None, count=None):
  items = {} if count is None else {'completed': completed, 'count': count}
  install.status('verify', text, phase='verifying', stage=stage, **items)


def recorded_windows(directory, config, needed):
  from openpilot.selfdrive.alpamayo.history import measured_history
  import zstandard
  from openpilot.cereal import log
  sources = {SERVICES.get(k, k): k for k in STATE_LIMITS}
  states = {k: [] for k in sources.values()}
  cameras = {k: {} for k in CAMERAS}
  indexes = {k: {} for k in CAMERAS}
  with zstandard.open(directory/'rlog.zst', 'rb') as stream:
    data = stream.read((160 << 20) + 1)
  if len(data) > 160 << 20:
    raise ValueError('Replay segment exceeds the memory budget')
  mici = False
  for event in log.Event.read_multiple_bytes(data):
    kind, stamp = event.which(), int(event.logMonoTime)
    if kind == 'deviceState' and event.valid:
      mici = str(event.deviceState.deviceType) == 'mici'
    elif kind in sources:
      msg = getattr(event, kind)
      key = sources[kind]
      value, valid = state_value(key, msg)
      t = int(msg.timestamp) if key == 'deviceMotion' else stamp
      if 0 < t <= stamp:
        states[key].append(State(t, stamp, value if valid and event.valid else None, valid and event.valid))
    else:
      for cam, (idx_name, cam_name, _) in VIDEO.items():
        if kind == idx_name and event.valid:
          idx = getattr(event, kind)
          if idx.segmentNum == int(directory.name.rsplit('--', 1)[1]):
            key = (idx.frameId, idx.timestampEof, idx.timestampSof)
            indexes[cam][key] = idx.segmentId if key not in indexes[cam] else None
        elif kind == cam_name and event.valid:
          cs = getattr(event, kind)
          if str(cs.sensor) == 'os04c10' and 0 < cs.timestampSof <= cs.timestampEof:
            cameras[cam][(cs.frameId, cs.timestampEof)] = cs.timestampSof
  del data
  if not mici:
    raise ValueError('Recording is not from C4')
  if any(not any(row.valid for row in states[k]) for k in ('deviceMotion', 'carParams', 'extrinsicsCalibration', 'carState', 'vehicleParameters')):
    return
  # Use three consecutive plans and only decode their ten-image windows.
  rows = {k: sorted((sof, fid, eof, indexes[k][fid, eof, sof]) for (fid, eof), sof in cameras[k].items()
                    if indexes[k].get((fid, eof, sof)) is not None) for k in CAMERAS}
  times = {k: [r[0] for r in rows[k]] for k in CAMERAS}
  prep = Preparer(config['geometry'], default_navigation=config['default_navigation'], navigation_within_m=config['navigation_within_m'])
  selections = []
  pending = set(needed)
  for rows_ in states.values():
    rows_.sort(key=lambda row: (row.stamp, row.received))
  stamps = {kind: [r.stamp for r in rows_] for kind, rows_ in states.items()}

  def window(kind, start, end, receipt):
    rows_ = states[kind][bisect_left(stamps[kind], start):bisect_right(stamps[kind], end)]
    # Match live Store replacement, retaining only revisions received by the deadline.
    return tuple({r.stamp: r for r in rows_ if r.received <= receipt}.values())
  for query in times[6][::5]:
    frames = []
    for cam in CAMERAS:
      for offset in OFFSETS_NS:
        target = query + offset
        i = bisect_right(times[cam], min(query, target + FRAME_SLACK_NS)) - 1
        if i < 0 or target-times[cam][i] > FRAME_TOLERANCE_NS:
          continue
        sof, fid, eof, idx = rows[cam][i]
        frames.append((Frame(cam, fid, sof, eof, eof, eof, None, 'nv12'), idx))
    if len(frames) != 10 or any(len({f.frame_id for f, _ in frames if f.camera == k}) != 5 for k in CAMERAS):
      selections.clear()
      continue
    now = max(f.eof_ns for f, _ in frames)
    history = {k: window(k, 0 if k == 'carParams' else query-3_500_000_000, now, now) for k in states}
    selection = Selection(query, now, tuple(f for f, _ in frames), history, {})
    try:
      cs, _ = required(history['carState'], query, STATE_LIMITS['carState'])
      if cs['vEgo'] < 2.:
        raise Unavailable('Moving replay required')
      cal, _ = required(history['extrinsicsCalibration'], query, STATE_LIMITS['extrinsicsCalibration'])
      # Future motion is used exclusively for scoring, never placed in Selection.
      horizon = query+1_900_000_000
      motion = window('deviceMotion', query-200_000_000, horizon, horizon+100_000_000)
      xyz, rotation, _ = measured_history(motion, horizon, cal['rpyCalib'])
      ground = (xyz[0]-xyz[0, 0]) @ rotation[0, 0]
      turn = rotation[0, 0].T @ rotation[0, 15]
      angle = np.arctan2(turn[1, 0], turn[0, 0])
      scenario = 'left' if angle > .1 else 'right' if angle < -.1 else 'straight' if abs(angle) < .04 else None
      if scenario not in pending:
        raise Unavailable('Scenario already covered')
      prep.state_inputs(selection)
      for f, _ in frames:
        required(history['extrinsicsCalibration'], f.sof_ns, STATE_LIMITS['extrinsicsCalibration'])
    except Unavailable:
      selections.clear()
      continue
    if selections and (query-selections[-1][0].query_ns > 400_000_000 or selections[-1][3] != scenario):
      selections.clear()
    selections.append((selection, frames, ground[1:16, :2], scenario))
    if len(selections) == 3:
      yield selections
      pending.remove(scenario)
      if not pending:
        return
      selections = []


class RecordingUnavailable(ValueError):
  pass


def decode_windows(directory, config, selections):
  import av
  from functools import partial
  from openpilot.selfdrive.alpamayo.camera_input import calibrated_image
  prep = Preparer(config['geometry'], sampler=partial(calibrated_image, cache_dir=config['cache']),
                  default_navigation=config['default_navigation'], navigation_within_m=config['navigation_within_m'])
  pixels = {}
  for cam, (_, _, filename) in VIDEO.items():
    wanted = {idx for _, frames, _, _ in selections for f, idx in frames if f.camera == cam}
    try:
      with av.open(str(directory/filename)) as video:
        if not video.streams.video:
          raise RecordingUnavailable('Recording contains no video')
        for i, frame in enumerate(video.decode(video=0)):
          if i in wanted:
            if (frame.width, frame.height) != (1344, 760):
              raise RecordingUnavailable('Unexpected recorded camera size')
            packed = frame.to_ndarray(format='nv12')
            packed.flags.writeable = False
            pixels[cam, i] = packed
          if i >= max(wanted):
            break
    except (OSError, av.FFmpegError) as exc:
      raise RecordingUnavailable(f'Cannot read paired camera video: {exc}') from exc
    if any((cam, i) not in pixels for i in wanted):
      raise RecordingUnavailable('Recording ends before its indexed camera frames')
  samples = []
  for selection, frames, ground, scenario in selections:
    exact = tuple(replace(f, pixels=pixels[f.camera, idx]) for f, idx in frames)
    samples.append((*prep.prepare(replace(selection, frames=exact)), ground, scenario))
  return samples


def replay_recordings(root):
  candidates = []
  inventory = hashlib.sha256()
  for directory in sorted(root.glob('*--*')):
    if not directory.name.rsplit('--', 1)[-1].isdigit() or any(directory.glob('*.lock')):
      continue
    try:
      files = [(directory/name).stat() for name in ('rlog.zst', 'fcamera.hevc', 'ecamera.hevc')]
      if any(not S_ISREG(file.st_mode) or not file.st_size for file in files):
        continue
      candidates.append((directory.stat().st_mtime_ns, directory))
    except OSError:
      continue  # loggerd may rotate or delete a segment while it is being listed
    inventory.update(repr((directory.name, [(file.st_size, file.st_mtime_ns) for file in files])).encode())
  return [directory for _, directory in sorted(candidates, reverse=True)], inventory.hexdigest()


def score_prediction(result, source_speed, ground, scenario, index, total):
  from openpilot.selfdrive.alpamayo.planner import MAX_LATENCY
  prediction = result['prediction']
  trajectory = np.asarray(prediction['xyz'])[0]
  speed = np.linalg.norm(trajectory[0, :2]) / .1
  forward, lateral = np.max(np.abs(trajectory[:15, :2]-ground), axis=0)
  latency = result['inference_ms']
  label = f'{scenario} replay {index}/{total}'
  errors = []
  if not 0 < latency <= MAX_LATENCY / 1e6:
    errors.append(f'{label} missed the latency limit: {latency:.1f} ms (max {MAX_LATENCY / 1e6:g} ms)')
  if not abs(speed-source_speed) <= 2.:
    errors.append(f'{label} speed error: predicted {speed:.2f}, recorded {source_speed:.2f} m/s')
  if not (lateral <= .5 and forward <= 2.):
    errors.append(f'{label} exceeded the 1.5 s trajectory error limit: lateral {lateral:.2f} m, forward {forward:.2f} m')
  # ShadowAdapter disables per-stage GPU fences. These timings cover host work and any waits within a stage.
  metrics = prediction.get('selected_metrics', {})
  return {'sample': index, 'scenario': scenario, 'inference_ms': round(latency, 1), 'lateral_error_m': round(float(lateral), 3),
          'forward_error_m': round(float(forward), 3), 'speed_error_m_s': round(float(speed-source_speed), 3),
          'stage_wall_ms': {k: round(v, 1) for k, v in prediction.get('timings_ms', {}).items()},
          'generated_tokens': prediction.get('generated_tokens'), 'vision_hits': metrics.get('vision_hits'),
          'vision_misses': metrics.get('vision_misses'), 'uploaded_pixel_bytes': metrics.get('uploaded_pixel_bytes'), 'errors': errors}


def qualify(root):
  import capnp
  import zstandard
  from openpilot.selfdrive.alpamayo.runtime import load_adapter, run_prediction, warmup_adapter
  config = json.loads(install.CONFIG.read_bytes())
  candidates, inventory = replay_recordings(root)
  needed = {'left', 'right', 'straight'}
  samples = []
  for index, directory in enumerate(candidates, 1):
    progress('scan', 'Checking paired recordings', index, len(candidates))
    try:
      windows = list(recorded_windows(directory, config, needed))
    except (OSError, ValueError, KeyError, EOFError, capnp.KjException, zstandard.ZstdError):
      continue
    for selections in windows:
      try:
        decoded = decode_windows(directory, config, selections)
      except RecordingUnavailable:
        continue  # The indices survived but the matching images did not. Try the next recording.
      samples.extend(decoded)
      needed.remove(selections[0][3])
    if not needed:
      break
  if needed:
    detail = 'Missing synchronized C4 replay recordings: '+', '.join(sorted(needed))
    install.status('waiting_recordings', detail, inventory=inventory)
    return False
  for scene in ('straight', 'left', 'right'):
    if sum(scenario == scene for _, _, _, scenario in samples) != 3:
      raise ValueError(f'Incomplete {scene} replay: three recorded samples are required')
  with ExitStack() as stack:
    progress('load', 'Loading model on eGPU')
    start = time.monotonic()
    adapter = load_adapter(config)
    stack.callback(adapter.close)
    loaded = time.monotonic()
    progress('warmup', 'Warming up GPU inference')
    warmup_adapter(adapter)
    warmed = time.monotonic()
    scores = []
    for index, (arrays, meta, ground, scenario) in enumerate(samples, 1):
      progress('predict', 'Checking recorded trajectories', index, len(samples))
      result = run_prediction(adapter, arrays, meta, hash_inputs=False)
      score = score_prediction(result, meta['vehicle_history']['speed_m_s'], ground, scenario, index, len(samples))
      print('Alpamayo replay sample '+json.dumps(score), flush=True)
      scores.append(score)
    failures = [score for score in scores if score['errors']]
    if failures:
      raise ValueError(f"{len(failures)}/{len(scores)} samples failed. {failures[0]['errors'][0]}")
    report = {'arch': adapter.manifest['arch'], 'vram_bytes': adapter.manifest.get('vram_bytes'),
              'nominal_vram_bytes': adapter.manifest.get('nominal_vram_bytes'), 'samples': scores,
              'weights': adapter.manifest['fp8_weights_sha256'], 'load_s': round(loaded-start, 2), 'warmup_s': round(warmed-loaded, 2)}
    if 'projection_sha256' in adapter.manifest:
      report.update({key: adapter.manifest[key] for key in ('selection_id', 'projection_sha256', 'package_sha256')})
    progress('finish', 'Finishing GPU replay')
  install.write(install.ROOT/'replay-result.json', json.dumps(report)+'\n')
  return True


if __name__ == '__main__':
  try:
    sys.exit(0 if qualify(Path(sys.argv[1])) else 2)
  except Exception as exc:
    install.status('error', f'{type(exc).__name__}: {exc}'[:640])
    raise
