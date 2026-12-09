"""Export lossless frame images paired with original encoded IDs and confirmed camera exposure times."""

import argparse
import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from openpilot.system.loggerd.driving_metadata import driving_metadata
from openpilot.tools.lib.helpers import RE


def segment_directory(directory):
  """Return archive root, route ID and segment number for device and archive layouts."""
  match = re.fullmatch(rf"{RE.LOG_ID}--(?P<segment>[0-9]+)", directory.name)
  if match:
    return directory.parent, match["log_id"], int(match["segment"])
  if re.fullmatch(r"[0-9]+", directory.name) and re.fullmatch(RE.LOG_ID, directory.parent.name):
    return directory.parent.parent, directory.parent.name, int(directory.name)
  raise ValueError("expected an original <route>--<segment> or <route>/<segment> directory")


def recording_sources(video, logs, camera, segment_num, recording):
  video = video.resolve(strict=True)
  expected = "fcamera.hevc" if camera == "road" else "ecamera.hevc"
  if video.name != expected or not video.is_file():
    raise ValueError(f"expected original {expected} for this camera")
  root, route, num = segment_directory(video.parent)
  if num != segment_num or recording is not None and recording != route:
    raise ValueError("video directory disagrees with requested recording or segment number")

  seen_segments = set()
  has_video_log = False
  for path in logs:
    log = path.resolve(strict=True)
    if log.name not in ("rlog", "rlog.bz2", "rlog.zst") or not log.is_file():
      raise ValueError("expected original rlog, rlog.bz2 or rlog.zst")
    log_root, log_route, log_num = segment_directory(log.parent)
    if log_root != root or log_route != route or abs(num - log_num) > 1 or log_num in seen_segments:
      raise ValueError("rlogs must come from distinct segments of this route next to the video segment")
    seen_segments.add(log_num)
    has_video_log |= log.parent == video.parent
  if not has_video_log:
    raise ValueError("include the original rlog in the same segment directory as the video")
  return route


def video_exposures(path):
  with path.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
  times = {}
  with path.open("rb") as stream:
    for sample in driving_metadata(stream, "hevc"):
      fid, timestamp = sample.get("frame_id"), sample.get("frame_mono_ns")
      if type(fid) is not int or type(timestamp) is not int or timestamp <= 0 or fid in times:
        raise ValueError("invalid or duplicate video exposure in driving SEI")
      times[fid] = timestamp
  return digest, times


def rlog_set_sha256(paths):
  digest = hashlib.sha256()
  for path in paths:
    with Path(path).open("rb") as source:
      digest.update(hashlib.file_digest(source, "sha256").digest())
  return digest.hexdigest()


def exposure_index(events, camera, segment_num, video_times=None):
  prefix = "road" if camera == "road" else "wideRoad"
  enc, state = {}, {}
  for event in events:
    service = event.which()
    if not event.valid or service not in (prefix + "EncodeIdx", prefix + "CameraState"):
      continue
    msg = getattr(event, service)
    fid, eof = int(msg.frameId), int(msg.timestampEof)
    if service.endswith("EncodeIdx"):
      if msg.segmentNum != segment_num:
        continue
      if video_times and video_times.get(fid) != (int(msg.timestampSof) or eof):
        raise ValueError("video driving SEI disagrees with the encoded frame ID or exposure time")
      i = int(msg.segmentId)
      if i in enc and enc[i] != (fid, eof):
        raise ValueError("conflicting encoder metadata for one picture")
      enc[i] = (fid, eof)
    else:
      if fid in state and state[fid] != eof:
        raise ValueError("conflicting camera-state exposure")
      state[fid] = eof
  if not enc or sorted(enc) != list(range(len(enc))):
    raise ValueError("incomplete segment presentation index")
  ordered = [enc[i] for i in range(len(enc))]
  if video_times and len(video_times) != len(ordered):
    raise ValueError("video driving SEI does not cover exactly the encoded frames")
  if any(eof <= 0 or state.get(fid) != eof for fid, eof in ordered):
    raise ValueError("missing matching camera frame ID/EOF; include adjacent rlog if the segment crosses file boundaries")
  if any(f2 <= f1 or t2 <= t1 for (f1, t1), (f2, t2) in zip(ordered, ordered[1:], strict=False)):
    raise ValueError("frame ID/EOF not increasing in presentation order")
  return ordered


def main():
  import cv2

  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--rlog", type=Path, nargs="+", required=True)
  parser.add_argument("--video", type=Path, required=True)
  parser.add_argument("--recording", help="optional original route ID to verify against the segment directory")
  parser.add_argument("--segment-num", type=int, required=True)
  parser.add_argument("--camera", choices=("road", "wide"), required=True)
  parser.add_argument("--output", type=Path, required=True)
  args = parser.parse_args()
  if args.output.exists():
    parser.error("output directory already exists")
  recording = recording_sources(args.video, args.rlog, args.camera, args.segment_num, args.recording)
  from openpilot.tools.lib.logreader import LogReader

  rlog_digest = rlog_set_sha256(args.rlog)
  video_digest, video_times = video_exposures(args.video)
  ordered = exposure_index((event for path in args.rlog for event in LogReader([str(path)])), args.camera, args.segment_num, video_times)
  video = cv2.VideoCapture(str(args.video), cv2.CAP_FFMPEG)
  if not video.isOpened():
    raise ValueError(f"could not open {args.video}")
  try:
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=args.output.parent) as tmp:
      folder = Path(tmp) / "frames"
      folder.mkdir()
      with (folder / "frames.jsonl").open("x", encoding="utf-8") as stream:
        for fid, eof in ordered:
          ok, image = video.read()
          if not ok:
            raise ValueError("video ended before final encoded picture")
          name = f"{fid}.png"
          if not cv2.imwrite(str(folder / name), image):
            raise OSError("could not write lossless frame")
          stream.write(
            json.dumps(
              {
                "image": name,
                "camera": args.camera,
                "recording": recording,
                "rlog_set_sha256": rlog_digest,
                "video_sha256": video_digest,
                "video_sei_verified": bool(video_times),
                "source_frame_id": fid,
                "source_eof_ns": eof,
                "source_size": [image.shape[1], image.shape[0]],
              }
            )
            + "\n"
          )
        if video.read()[0]:
          raise ValueError("video contains unindexed pictures")
      folder.rename(args.output)
  finally:
    video.release()


if __name__ == "__main__":
  main()
