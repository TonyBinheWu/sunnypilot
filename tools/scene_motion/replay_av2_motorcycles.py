"""Score display-only motorcycle headings on the fixed Argoverse 2 front-camera clips.

Use the sensor dataset's split/log directory layout. Annotations are used for
scoring after prediction. No cuboid, track ID or expected heading enters Lens.
"""

import argparse
from collections import Counter
import csv
import itertools
import json
import math
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pyarrow.feather as feather

from openpilot.selfdrive.ui.onroad.scene_objects import Lens, LensFrame, RoadDetector, preview_size, project, resized_bgr


CLIPS = Path(__file__).with_name("av2_motorcycle_clips.csv")
CAMERA = "ring_front_center"


def rotation(row):
  w, x, y, z = (row[f"q{key}"] for key in "wxyz")
  return np.array(
    [
      [1 - 2 * y * y - 2 * z * z, 2 * x * y - 2 * z * w, 2 * x * z + 2 * y * w],
      [2 * x * y + 2 * z * w, 1 - 2 * x * x - 2 * z * z, 2 * y * z - 2 * x * w],
      [2 * x * z - 2 * y * w, 2 * y * z + 2 * x * w, 1 - 2 * x * x - 2 * y * y],
    ]
  )


def position(row):
  return np.array([row["tx_m"], row["ty_m"], row["tz_m"]])


def nearest(stamps, t):
  i = np.searchsorted(stamps, t)
  return int(min(stamps[max(0, i - 1) : i + 1], key=lambda stamp: abs(int(stamp) - t)))


def visible_box(ann, lidar_pose, camera_pose, extrinsics, intrinsics, size):
  dimensions = [ann["length_m"], ann["width_m"], ann["height_m"]]
  corners = np.array(list(itertools.product((-0.5, 0.5), repeat=3))) * dimensions
  ego = corners @ rotation(ann).T + position(ann)
  world = ego @ rotation(lidar_pose).T + position(lidar_pose)
  at_exposure = (world - position(camera_pose)) @ rotation(camera_pose)
  camera = (at_exposure - position(extrinsics)) @ rotation(extrinsics)
  if camera[:, 2].min() < 0.1:
    return None
  uv = camera @ intrinsics.T
  uv = uv[:, :2] / uv[:, 2, None]
  low, high = uv.min(axis=0), uv.max(axis=0)
  lo, hi = np.maximum(low, 0), np.minimum(high, size)
  if min(high - low) < 10 or min(hi - lo) <= 0 or np.prod(hi - lo) < 0.6 * np.prod(high - low):
    return None
  return np.array([*(lo / size), *(hi / size)])


def preview(path):
  bgr = cv2.imread(str(path))
  if bgr is None:
    raise FileNotFoundError(path)
  h, w = bgr.shape[:2]
  flat = cv2.cvtColor(bgr, cv2.COLOR_BGR2YUV_I420).ravel()
  y, u, v = np.split(flat, [w * h, w * h + w * h // 4])
  buf = SimpleNamespace(width=w, height=h, stride=w, uv_offset=w * h, data=np.concatenate((y, np.stack((u, v), axis=1).ravel())))
  return resized_bgr(buf, *preview_size(w, h))


class ObserveBoxes:
  def __init__(self, detector):
    self.detector = detector

  def detect(self, image):
    self.boxes = self.detector.detect(image)
    return self.boxes


def match_heading(frame, boxes, tracks, truth, sign):
  ranked = []
  for kind, box in boxes:
    if kind != "motorcycle":
      continue
    low, wh = np.split(np.asarray(box), 2)
    intersection = np.maximum(0, np.minimum(low + wh, truth[2:]) - np.maximum(low, truth[:2])).prod()
    union = wh.prod() + (truth[2:] - truth[:2]).prod() - intersection
    ranked.append((intersection / max(1e-9, union), box))
  if not ranked:
    return {"status": "miss"}
  iou, box = max(ranked, key=lambda value: value[0])
  if iou < 0.4:
    return {"status": "miss"}
  point = project(box, frame.size, frame.inverse, frame.calibration[-1]) if box[0] >= 0 and box[0] + box[2] <= 1 else None
  row = next((r for r in tracks if point and r[0] == "motorcycle" and math.dist(r[1:3], point) < 1e-4), None)
  result = {"iou": float(iou), "box": list(map(float, box))}
  if row is None:
    return {**result, "status": "image_only"}
  result.update(forward_m=float(row[1]), right_m=float(row[2]))
  if row[3] is None:
    return {**result, "status": "unconfirmed"}
  lateral = math.sin(row[3]) * (1 if sign == "LtoR" else -1)
  status = "oblique"
  if abs(lateral) >= math.sqrt(0.5):
    status = "correct" if lateral > 0 else "opposite"
  return {**result, "status": status, "heading_rad": float(row[3])}


def replay(root, clip, detector, stride):
  log = root / clip["split"] / clip["log"]

  def sensor_row(filename):
    records = feather.read_table(log / "calibration" / filename).to_pylist()
    return next(row for row in records if row["sensor_name"] == CAMERA)

  c, ext = sensor_row("intrinsics.feather"), sensor_row("egovehicle_SE3_sensor.feather")
  size = c["width_px"], c["height_px"]
  k = np.array([[c["fx_px"], 0, c["cx_px"]], [0, c["fy_px"], c["cy_px"]], [0, 0, 1]])
  inverse = np.linalg.inv(k @ rotation(ext).T @ np.diag([1, -1, -1]))
  poses = {p["timestamp_ns"]: p for p in feather.read_table(log / "city_SE3_egovehicle.feather").to_pylist()}
  pose_ts = sorted(poses)
  ann = feather.read_table(log / "annotations.feather")
  lidar = sorted(set(ann["timestamp_ns"].to_pylist()))
  track = ann.filter(ann["track_uuid"].to_numpy() == clip["track"]).to_pylist()
  labels = {a["timestamp_ns"]: a for a in track if a["category"] == "MOTORCYCLE"}
  first, last = int(clip["first_ns"]), int(clip["last_ns"])
  # Preserve the 1.6 s unscored warm-up and 5 Hz reference sampling.
  ticks = lidar[max(0, int(np.searchsorted(lidar, first)) - 16) : int(np.searchsorted(lidar, last)) + 1 : 2]
  camera_dir = log / "sensors/cameras" / CAMERA
  stamps = sorted(int(p.stem) for p in camera_dir.glob("*.jpg"))
  if not stamps:
    raise FileNotFoundError(camera_dir)
  rows = []
  for phase in range(stride):
    lens, observer = Lens("road", None), ObserveBoxes(detector)
    for i in range(phase, len(ticks), stride):
      t = ticks[i]
      ct = nearest(stamps, t)
      if abs(t - ct) > 26_000_000:
        raise ValueError(f"Missing synchronized image for {clip['log']} at {t}")
      ts, prev = nearest(pose_ts, ct), nearest(pose_ts, ct - 100_000_000)
      dt = (ts - prev) * 1e-9
      if dt <= 0:
        continue
      p, p0 = poses[ts], poses[prev]
      speed = (rotation(p0).T @ (position(p) - position(p0)))[0] / dt
      turn = rotation(p0).T @ rotation(p)
      ego = (max(0.0, speed), -math.atan2(turn[1, 0], turn[0, 0]) / dt) if speed > -0.12 else None
      elapsed = 1 + (ct - ticks[0]) * 1e-9
      img = preview(camera_dir / f"{ct}.jpg")
      frame = LensFrame("road", i, round(elapsed * 1e9), elapsed, img, size, inverse, (0.0, 0.0, 0.0, ext["tz_m"]), c["fx_px"], ego)
      objects, _ = lens.classify(frame, observer)
      if first <= t <= last and t in labels:
        bounds = visible_box(labels[t], poses[t], p, ext, k, size)
        if bounds is not None:
          result = match_heading(frame, observer.boxes, objects, bounds, clip["direction"])
          rows.append(dict(log=clip["log"], track=clip["track"], camera_ns=ct, direction=clip["direction"], **result))
  return rows


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("dataset", type=Path, help="Argoverse 2 sensor root containing train/<log-id>/")
  parser.add_argument("--model", choices=("efficientdet", "nano", "quality"), default="nano")
  parser.add_argument("--stride", type=int, choices=(1, 3), default=1, help="3 checks independent 0.6 s phases on the same denominator")
  parser.add_argument("--json", type=Path)
  args = parser.parse_args()
  cv2.setNumThreads(1)
  if args.model == "efficientdet":
    detector = RoadDetector()
  else:
    from openpilot.selfdrive.ui.onroad.scene_yolox import YoloDetector

    detector = YoloDetector(0.35, 640) if args.model == "quality" else YoloDetector(0.25, 416)
  results = []
  with CLIPS.open(newline="") as f:
    for clip in csv.DictReader(f):
      results.extend(replay(args.dataset, clip, detector, args.stride))
  for direction in ("LtoR", "RtoL"):
    print(direction, dict(Counter(row["status"] for row in results if row["direction"] == direction)))
  if args.json:
    args.json.write_text(json.dumps(results, indent=2) + "\n")


if __name__ == "__main__":
  main()
