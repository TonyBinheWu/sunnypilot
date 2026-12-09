import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from . import hexagon_scene_replay as scene
from .hexagon_scene_frames import exposure_index, recording_sources, video_exposures
from openpilot.system.loggerd.driving_metadata import UUID


def row(fid, eof=None, camera="road"):
  return {
    "recording": "one",
    "camera": camera,
    "source_frame_id": fid,
    "source_eof_ns": (fid + 1) * 50_000_000 if eof is None else eof,
    "source_size": [64, 32],
    "image": "frame.png",
  }


def contracts(tmp_path):
  example = json.loads(Path(scene.__file__).with_name("hexagon_scene_contracts.example.json").read_text())
  for name, spec in example.items():
    payload = name.encode()
    (tmp_path / spec["dlc"]).write_bytes(payload)
    spec["sha256"] = hashlib.sha256(payload).hexdigest()
  return example


@pytest.mark.parametrize("hz,paint", [(5, [0, 4, 8, 12, 16]), (10, list(range(0, 20, 2)))])
def test_source_cadence_missing_exposures_and_sub_ms_jitter(hz, paint):
  samples = [row(i, (i + 1) * 50_000_000 - (i % 3) * 300_000) for i in range(20) if i != 5]
  eligible = [(r["source_frame_id"], t) for r, t, ok in scene.admissions(samples, hz) if ok]
  assert [i for i, t in eligible if t == "paint"] == paint
  assert [i for i, t in eligible if t == "object"] == [i for i in range(1, 20, 2) if i != 5]


@pytest.mark.parametrize("hz,paint", [(5, 4), (10, 8)])
def test_synthetic_20_hz_exposure_jitter_preserves_nominal_admissions(hz, paint):
  jitter_ms = (0, 4, -3, 2, -2, -5, 3, 5)
  data = [row(i + 1, 1 + (50 * i + jitter_ms[i % len(jitter_ms)]) * 1_000_000) for i in range(16)]
  eligible = [task for _, task, ok in scene.admissions(data, hz) if ok]
  assert eligible.count('object') == 8 and eligible.count('paint') == paint


def test_burst_near_a_slot_boundary_cannot_trigger_a_second_inference():
  data = [row(2 * i + 1, 1 + ms * 1_000_000) for i, ms in enumerate((0, 86, 88, 90, 173, 174, 185, 189, 690, 691))]
  times = [r['source_eof_ns'] for r, _, ok in scene.admissions(data, 10) if ok]
  assert times == [1 + ms * 1_000_000 for ms in (0, 88, 189, 690)]


@pytest.mark.parametrize("second", [row(0), row(2, 1), row(1, camera="wide"), {**row(1), "recording": "two"}])
def test_cannot_merge_streams_or_reuse_exposure(tmp_path, second):
  path = tmp_path / "frames.jsonl"
  path.write_text("\n".join(json.dumps(r) for r in (row(0), second)))
  with pytest.raises(ValueError):
    list(scene.frames(path))


def test_export_matches_encoder_to_camera_clock_and_picture_order():
  def ev(service, **fields):
    return SimpleNamespace(valid=True, which=lambda: service, **{service: SimpleNamespace(**fields)})

  events = [
    ev("roadEncodeIdx", frameId=20, timestampEof=30, segmentId=0, segmentNum=2),
    ev("roadCameraState", frameId=20, timestampEof=30),
    ev("roadCameraState", frameId=21, timestampEof=80),
    ev("roadEncodeIdx", frameId=21, timestampEof=80, segmentId=1, segmentNum=2),
  ]
  assert exposure_index(events[::-1], "road", 2) == [(20, 30), (21, 80)]
  events[0].roadEncodeIdx.timestampSof = 28
  events[3].roadEncodeIdx.timestampSof = 0
  assert exposure_index(events, "road", 2, {20: 28, 21: 80}) == [(20, 30), (21, 80)]
  for times in ({20: 30, 21: 80}, {20: 28}, {20: 28, 21: 80, 22: 90}):
    with pytest.raises(ValueError, match="SEI"):
      exposure_index(events, "road", 2, times)
  with pytest.raises(ValueError):
    exposure_index(events[1:], "road", 2)
  events[1].roadCameraState.timestampEof = 35
  with pytest.raises(ValueError):
    exposure_index(events, "road", 2)


@pytest.mark.parametrize("nested", [False, True])
def test_recording_sources_bind_video_rlog_and_segment(tmp_path, nested):
  route = "00000001--aaaaaaaaaa"
  def file(route_id, index, name):
    directory = tmp_path / route_id / str(index) if nested else tmp_path / f"{route_id}--{index}"
    directory.mkdir(exist_ok=True, parents=True)
    target = directory / name
    target.touch()
    return target

  video = file(route, 2, "fcamera.hevc")
  log = file(route, 2, "rlog.zst")
  adjacent = file(route, 1, "rlog.bz2")
  assert recording_sources(video, [log, adjacent], "road", 2, None) == route
  other = file("00000002--bbbbbbbbbb", 2, "rlog.zst")
  for logs, camera, number, identity in (([other], "road", 2, None), ([adjacent], "road", 2, None),
                                         ([log], "wide", 2, None), ([log], "road", 1, None), ([log], "road", 2, "other"),
                                         ([log, file(route, 6, "rlog")], "road", 2, None), ([log, log], "road", 2, None)):
    with pytest.raises(ValueError):
      recording_sources(video, logs, camera, number, identity)
  orphan_video = tmp_path / "fcamera.hevc"
  orphan_video.touch()
  with pytest.raises(ValueError, match="directory"):
    recording_sources(orphan_video, [log], "road", 2, route)


def test_video_digest_and_embedded_camera_exposure(tmp_path):
  src = tmp_path / "fcamera.hevc"
  src.write_bytes(b"\0\0\1\x26\1\x80")
  assert video_exposures(src) == (hashlib.sha256(src.read_bytes()).hexdigest(), {})
  payload = UUID + json.dumps({"schema": "formosa.drive.v1", "frame_id": 2, "frame_mono_ns": 100}).encode()
  nal = b"\0\0\1\x4e\1\x05" + bytes([len(payload)]) + payload + b"\x80"
  src.write_bytes(nal)
  assert video_exposures(src) == (hashlib.sha256(nal).hexdigest(), {2: 100})
  src.write_bytes(nal * 2)
  with pytest.raises(ValueError, match="duplicate"):
    video_exposures(src)


def test_contract_requires_pinned_export_labels_shapes_and_encodings(tmp_path):
  specs = contracts(tmp_path)
  expected = scene.model_contract("object", specs["object"], tmp_path)
  assert expected["output_shape"] == (1, 3549, 10)
  for change in ({"sha256": "wrong"}, {"labels": ["car"] * 5}, {"output_layout": "incorrect"}, {"roi": [0, 0.5, 1, 1]}):
    with pytest.raises(ValueError):
      scene.model_contract("object", {**specs["object"], **change}, tmp_path)
  for change in ({"encoding": "integer_disparity"}, {"mask_size": [416, 416]}):
    with pytest.raises(ValueError):
      scene.model_contract("paint", {**specs["paint"], **change}, tmp_path)


def test_source_pixels_inverse_mapping_unknown_and_class_order(tmp_path):
  specs = contracts(tmp_path)
  obj = scene.model_contract("object", specs["object"], tmp_path)
  paint = scene.model_contract("paint", specs["paint"], tmp_path)
  image = np.full((32, 64, 3), (10, 20, 30), dtype=np.uint8)
  data, _, content = scene.prepare(image, obj)
  assert tuple(data[0, 0, 0]) == (10, 20, 30) and tuple(data[0, -1, 0]) == (114, 114, 114)
  pred = np.zeros(obj["output_shape"], np.float32)
  pred[0, 0] = [2, 2, 0, 0, 1, 0, 0, 0, 0.9, 0]
  boxes = scene.decode_objects(pred, obj, (64, 32), content)
  pred[0, 1, 4] = -np.finfo(np.float32).eps  # observed ARM sigmoid rounding
  pred[0, 0, 4] = np.nextafter(np.float32(1), np.float32(2))
  assert scene.decode_objects(pred, obj, (64, 32), content) == boxes
  pred[0, 1, 4] = -0.01
  with pytest.raises(ValueError, match="probability head"):
    scene.decode_objects(pred, obj, (64, 32), content)
  for bad in (np.nan, np.inf):
    pred[0, 1, 4] = bad
    with pytest.raises(ValueError, match="nonfinite"):
      scene.decode_objects(pred, obj, (64, 32), content)
  assert boxes[0]["label"] == "tl_yellow"
  assert boxes[0]["xyxy"] == pytest.approx(np.array([12, 12, 20, 20]) * 64 / 416)
  data, roi, content = scene.prepare(image, paint)
  assert roi == (0, 16, 64, 32) and content == (512, 256)
  assert data[0, 0, 0] == pytest.approx((np.array([30, 20, 10]) - [123.675, 116.28, 103.53]) / [58.395, 57.12, 57.375])
  raw = np.zeros(paint["output_shape"], np.float32)
  raw[0, 1, 2, 5] = 8
  ids, conf = scene.decode_paint(raw, paint)
  assert ids[1, 2] == 5 and ids[0, 0] == 255 and conf[1, 2] > 0.99
  with pytest.raises(ValueError):
    scene.decode_paint(raw, {**paint, "encoding": "probabilities"})


def test_replay_single_worker_skips_late_frames_and_preserves_output_identity(tmp_path, monkeypatch):
  specs = contracts(tmp_path)
  specs["paint"]["mask_size"] = [128, 64]  # exercise the smaller supported export too
  ticks = [0]
  monkeypatch.setattr(scene.time, "monotonic_ns", lambda: ticks[0])
  monkeypatch.setattr(scene.time, "sleep", lambda s: ticks.__setitem__(0, ticks[0] + round(s * scene.NS)))
  calls = []

  class FixtureModel:
    def __init__(self, task):
      self.task = task
      self.spec = scene.model_contract(task, specs[task], tmp_path)

    def infer(self, tensor):
      calls.append(self.task)
      ticks[0] += 145_000_000 if len(calls) == 1 else 1_000_000
      return np.zeros(self.spec["output_shape"], dtype=np.float32)

  manifest = tmp_path / "frames.jsonl"
  manifest.write_text("\n".join(json.dumps({**row(i), "video_sha256": "a"*64, "video_sei_verified": False}) for i in range(5)))
  assert cv2.imwrite(str(tmp_path / "frame.png"), np.zeros((32, 64, 3), np.uint8))
  result = tmp_path / "out"
  report = scene.replay(manifest, result, {k: FixtureModel(k) for k in scene.LABELS}, 10, 50, lambda: None)
  events = [json.loads(s) for s in (result / "events.jsonl").read_text().splitlines()]
  assert [e["status"] for e in events] == ["late_result", "expired_before_input", "ready", "ready", "ready"]
  assert calls == ["paint", "paint", "object", "paint"]
  assert report["tasks"]["paint"]["counts"] == {"late_result": 1, "ready": 2}
  with np.load(result / "paint-2.npz", allow_pickle=False) as saved:
    assert saved["source_frame_id"].item() == 2 and saved["source_eof_ns"].item() == 150_000_000
    assert saved["labels"].tolist() == specs["paint"]["labels"] and saved["camera"].item() == "road"
    assert saved["video_sha256"].item() == events[2]["video_sha256"] == "a"*64
    assert saved["video_sei_verified"].item() is events[2]["video_sei_verified"] is False
    assert saved["content_roi"].tolist() == [0, 0, 128, 64] and saved["roi"].tolist() == [0, 16, 64, 32]
