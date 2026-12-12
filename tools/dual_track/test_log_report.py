import bz2
import io
import json
import struct

import pytest
import zstandard

from .log_report import events, log, stream_events, summarize


def sample(frame, source='usbGpu', *, valid=True, age=24):
  msg = log.Event.new_message()
  data = msg.init('modelV2')
  msg.valid = valid
  data.frameId = frame
  data.timestampEof = frame * 50_000_000
  data.modelExecutionTime = age / 1000
  data.actionModelSource = source
  data.actionModelId = 'do-not-export-this-id'
  msg.logMonoTime = data.timestampEof + age * 1_000_000
  return msg.to_bytes()


@pytest.mark.parametrize('compress', [bytes, bz2.compress, zstandard.compress])
def test_full_rate_segment_measures_gap_without_exporting_raw_data(tmp_path, compress):
  path = tmp_path / 'rlog'
  unrelated = log.Event.new_message()
  unrelated.init('carState')
  path.write_bytes(compress(sample(38) + sample(39) + unrelated.to_bytes() + sample(41, 'internal', age=18)))
  report = summarize(events(path))
  assert report['valid_by_source'] == {'usbGpu': 2, 'internal': 1}
  assert report['usb_to_local'] == report['missing_frame_ids'] == report['transition_missing_frame_ids'] == 1
  assert report['message_gap_ms']['max'] == report['transition_gap_ms']['max'] == 94
  assert report['model_execution_ms']['usbGpu']['p95'] == 24
  assert report['gaps_over_50_ms'] == 1 and 'do-not-export' not in json.dumps(report)


@pytest.mark.parametrize('compress', [bytes, bz2.compress, zstandard.compress])
def test_stream_without_recording_separates_capture_execution_and_message_age(compress):
  segment = compress(sample(1, age=35) + sample(2, age=36) + sample(4, 'internal', age=50))
  with io.BufferedReader(io.BytesIO(segment)) as raw:
    report = summarize(stream_events(raw))
    assert not raw.closed
  assert report['camera_eof_gap_ms']['max'] == 100
  assert report['message_gap_ms']['max'] == 114
  assert report['message_gaps_at_least_100_ms'] == report['usb_execution_over_35_ms'] == report['eof_age_at_least_50_ms'] == 1


def test_streaming_zstd_logger_window_and_multiple_frames():
  encoder = zstandard.ZstdCompressor(level=5, write_content_size=False)
  ignored = log.Event.new_message()
  ignored.init('carState')
  payload = encoder.compress(ignored.to_bytes() * 4096 + sample(1)) + encoder.compress(sample(2))
  assert zstandard.get_frame_parameters(payload).window_size > 131072
  with io.BufferedReader(io.BytesIO(payload)) as raw:
    assert summarize(stream_events(raw))['valid_by_source'] == {'usbGpu': 2}


def camera(key, frame, skew=0, delay=20):
  msg = log.Event.new_message()
  data = msg.init(key)
  msg.valid = True
  data.frameId = frame
  data.timestampSof = 40_000_000 + skew
  data.timestampEof = 50_000_000 + skew
  msg.logMonoTime = data.timestampEof + delay * 1_000_000
  return msg.to_bytes()


@pytest.mark.parametrize('fault', [None, 'duplicate', 'skew', 'late', 'mismatch', 'absent'])
def test_camera_join_uses_two_distinct_ids_and_earliest_eof(fault):
  with log.Event.from_bytes(sample(1, age=47)) as event:
    model = event.as_builder()
  model.modelV2.frameIdExtra = 31
  model.modelV2.visionCameraInputs = 'roadWide'
  model.modelV2.modelExecutionTime = .018
  road = camera('roadCameraState', 1, 1 if fault == 'mismatch' else 0)
  wide = camera('wideRoadCameraState', 31, 21_000_000 if fault == 'skew' else 1_000_000, 51 if fault == 'late' else 27)
  data = road + model.to_bytes() + wide * (2 if fault == 'duplicate' else 0 if fault == 'absent' else 1)
  with io.BufferedReader(io.BytesIO(data)) as raw:
    result = summarize(stream_events(raw))['dual_camera']
  if fault:
    assert result['matched'] == 0 and result['unmatched'] == 1 and result['sof_skew_ms'] is None
  else:
    assert result['matched'] == 1 and result['unmatched'] == 0
    assert result['estimated_remaining_ms']['p50'] == 22
    assert result['state_to_model_excluding_execution_ms']['p50'] == 1
    assert result['below_budget_frames'] == {'15': 0, '20': 0, '25': 1, '35': 1}


@pytest.mark.parametrize('bad', [sample(1), sample(2, 'unknown'), sample(2, 'jetlink'), sample(2, valid=False), sample(2, age=0)])
def test_duplicate_invalid_or_unknown_breaks_transition(tmp_path, bad):
  path = tmp_path / 'rlog'
  path.write_bytes(sample(1) + bad + sample(3, 'internal'))
  report = summarize(events(path))
  assert report['invalid_or_unsupported'] == 1 and report['transition_gap_ms'] is None


@pytest.mark.parametrize('raw', [b'', b'ab', sample(1)[:-1], struct.pack('<II', 0, 2**32-1), struct.pack('<I', 600)])
def test_incomplete_or_unbounded_input_rejected(tmp_path, raw):
  path = tmp_path / 'rlog'
  path.write_bytes(raw)
  with pytest.raises(ValueError):
    summarize(events(path))
