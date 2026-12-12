"""Read a local, full-rate rlog segment. Output aggregate modelV2 timing only."""
import argparse
import bz2
from collections import Counter
from contextlib import ExitStack
import json
import math
from pathlib import Path
import struct

from openpilot.cereal import log

MAX_BYTES = 512 * 1024**2
MAX_EVENT = 16 * 1024**2
MAX_FRAMES = 20_000
MAX_ZSTD_WINDOW = 8 * 1024**2


def events(path):
  with Path(path).open('rb') as raw:
    yield from stream_events(raw)


def stream_events(raw):
  """Read a buffered, single segment without creating a copy of the recording."""
  # Stream one unpacked Cap'n Proto event at a time. Avoid implicit route lookup
  # and prevent a corrupt segment table from causing an unbounded allocation.
  with ExitStack() as stack:
    magic = raw.peek(4)[:4]
    if magic.startswith(b'BZh'):
      stream = stack.enter_context(bz2.BZ2File(raw))
    elif magic == b'\x28\xb5\x2f\xfd':
      import zstandard
      decoder = zstandard.ZstdDecompressor(max_window_size=MAX_ZSTD_WINDOW)
      stream = stack.enter_context(decoder.stream_reader(raw, read_across_frames=True, closefd=False))
    else:
      stream = raw
    total = 0

    def take(n):
      nonlocal total
      total += n
      if total > MAX_BYTES:
        raise ValueError('split large logs into individual segments')
      data = stream.read(n)
      if len(data) != n:
        raise ValueError('truncated event')
      return data

    while header := stream.read(4):
      total += len(header)
      if len(header) != 4:
        raise ValueError('truncated segment count')
      count = int.from_bytes(header, 'little') + 1
      if count > 512:
        raise ValueError('invalid segment count')
      sizes = take((count + (count % 2 == 0)) * 4)
      length = 8 * sum(struct.unpack_from(f'<{count}I', sizes))
      if not 0 < length <= MAX_EVENT:
        raise ValueError('invalid event size')
      with log.Event.from_bytes(header + sizes + take(length)) as event:
        yield event


def distribution(times):
  if not times:
    return None
  values = sorted(times)
  return {key: round(values[math.ceil(p * len(values)) - 1] / 1e6, 3)
          for key, p in [('p50', .50), ('p95', .95), ('p99_9', .999), ('max', 1.)]}


class CameraTiming:
  """Join the two actual camera events by ID. Store no images, car state or location."""
  def __init__(self):
    self.streams = {'roadCameraState': {}, 'wideRoadCameraState': {}}
    self.models = []

  def observe(self, key, event):
    stream = self.streams[key]
    data = getattr(event, key)
    if len(stream) >= MAX_FRAMES:
      raise ValueError('too many camera samples')
    # Repeated IDs are ambiguous even if the last occurrence is plausible.
    if data.frameId in stream or not event.valid or not 0 < data.timestampSof <= data.timestampEof <= event.logMonoTime:
      stream[data.frameId] = None
    else:
      stream[data.frameId] = (data.timestampSof, data.timestampEof, event.logMonoTime)

  def matches(self):
    from openpilot.selfdrive.modeld.camera_sync import MAX_CAMERA_SKEW_NS
    for main, extra, eof, stamp, elapsed in self.models:
      a = self.streams['roadCameraState'].get(main)
      b = self.streams['wideRoadCameraState'].get(extra)
      if not a or not b or a[1] != eof or max(a[2], b[2]) > stamp or abs(a[0]-b[0]) > MAX_CAMERA_SKEW_NS:
        continue
      yield main, extra, a, b, stamp, elapsed

  def cadence(self, count):
    """Return relative (dispatch, main SOF/EOF, wide SOF/EOF) only. Never splice over a hole."""
    if type(count) is not int or not 1 <= count <= 1000:
      raise ValueError('invalid frame count')
    slots = []
    previous = None
    for main, extra, a, b, _, _ in self.matches():
      now = max(a[2], b[2])
      if previous is None:
        origin = now
      elif (main != previous[0]+1 or extra != previous[1]+1 or not 0 < now - previous[2] <= 100_000_000 or
            a[1] <= previous[3] or b[1] <= previous[4]):
        raise ValueError('discontinuous camera sequence')
      if now - min(a[0], b[0]) > 200_000_000:
        raise ValueError('unbounded camera age')
      slots.append(tuple(t-origin for t in (now, a[0], a[1], b[0], b[1])))
      if len(slots) == count:
        return slots
      previous = main, extra, now, a[1], b[1]
    raise ValueError('insufficient matched camera frames')

  def report(self):
    skew, road_delay, wide_delay, remaining, residual = [], [], [], [], []
    for _, _, a, b, stamp, elapsed in self.matches():
      skew.append(abs(a[0]-b[0]))
      road_delay.append(a[2]-a[1])
      wide_delay.append(b[2]-b[1])
      # Camera state creation follows VIPC send. This is a proxy for arrival,
      # never the timestamp at which modeld actually started execution.
      remaining.append(min(a[1], b[1]) + 50_000_000 - max(a[2], b[2]))
      residual.append(stamp - max(a[2], b[2]) - elapsed)
    return {'matched': len(skew), 'unmatched': len(self.models)-len(skew), 'sof_skew_ms': distribution(skew),
            'road_eof_to_state_ms': distribution(road_delay), 'wide_eof_to_state_ms': distribution(wide_delay),
            'state_to_model_excluding_execution_ms': distribution(residual),
            'estimated_remaining_ms': distribution(remaining),
            'below_budget_frames': {str(ms): sum(t < ms*1_000_000 for t in remaining) for ms in (15, 20, 25, 35)}}


def summarize(records, *, cameras=None):
  counts = Counter()
  if cameras is None:
    cameras = CameraTiming()
  previous = last_eligible = None
  gaps, transitions, eof_age, camera_gaps = [], [], [], []
  expired = overrun = gaps_2x = 0
  executions = {'internal': [], 'usbGpu': []}
  invalid = missing = transition_missing = 0
  for event in records:
    key = event.which()
    if key in cameras.streams:
      cameras.observe(key, event)
    if key != 'modelV2':
      continue
    if invalid + counts.total() >= MAX_FRAMES:
      raise ValueError('too many model samples')
    model = event.modelV2
    frame, stamp, eof = model.frameId, event.logMonoTime, model.timestampEof
    source, elapsed = str(model.actionModelSource), model.modelExecutionTime
    if (not event.valid or source not in executions or not 0 < eof <= stamp or not math.isfinite(elapsed)
        or not 0 < elapsed <= 60 or (previous and (frame <= previous[0] or stamp <= previous[1] or eof <= previous[2]))):
      invalid += 1
      last_eligible = None
      continue
    if previous:
      gaps.append(stamp - previous[1])
      camera_gaps.append(eof - previous[2])
      gaps_2x += stamp - previous[1] >= 100_000_000
      missing += frame - previous[0] - 1
    if last_eligible == 'usbGpu' and source == 'internal':
      transitions.append(stamp - previous[1])
      transition_missing += frame - previous[0] - 1
    counts[source] += 1
    executions[source].append(round(elapsed * 1e9))
    if str(model.visionCameraInputs) == 'roadWide':
      cameras.models.append((frame, model.frameIdExtra, eof, stamp, executions[source][-1]))
    expired += stamp - eof >= 50_000_000
    overrun += source == 'usbGpu' and round(elapsed * 1e9) > 35_000_000
    eof_age.append(stamp - eof)
    previous = frame, stamp, eof
    last_eligible = source
  if not counts:
    raise ValueError('no valid dual-track modelV2 data')
  return {'valid_by_source': dict(counts), 'invalid_or_unsupported': invalid, 'missing_frame_ids': missing,
          'dual_camera': cameras.report(),
          'camera_eof_gap_ms': distribution(camera_gaps), 'eof_age_at_least_50_ms': expired,
          'usb_execution_over_35_ms': overrun, 'message_gaps_at_least_100_ms': gaps_2x,
          'model_execution_ms': {key: distribution(values) for key, values in executions.items()},
          'eof_to_message_ms': distribution(eof_age), 'message_gap_ms': distribution(gaps),
          'gaps_over_50_ms': sum(gap > 50_000_000 for gap in gaps),
          'usb_to_local': len(transitions), 'transition_gap_ms': distribution(transitions),
          'transition_missing_frame_ids': transition_missing}


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('segment', type=Path)
  print(json.dumps(summarize(events(parser.parse_args().segment)), indent=2))
