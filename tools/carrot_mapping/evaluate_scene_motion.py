"""Replay the frozen KITTI camera/IMU scenes. Labels are only used after prediction.

Supply the official KITTI Tracking training left images, labels, OXTS and
calibration. --images is the directory of per-sequence image directories.
The other arguments name the original three KITTI tracking download ZIPs.
An observations JSON can be retained locally; the report uses 1.2 s windows.
"""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import math
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import cv2
import numpy as np

from openpilot.selfdrive.ui.onroad.scene_objects import Lens, LensFrame, RoadDetector, preview_size, project, resized_bgr


@dataclass(frozen=True)
class Label:
  kind: str
  truncation: float
  occlusion: int
  box: tuple
  forward: float
  right: float


def labels_for(lines):
  labels = defaultdict(dict)
  for line in lines:
    fields = line.split()
    if int(fields[1]) >= 0:
      labels[int(fields[0])][int(fields[1])] = Label(
        fields[2], float(fields[3]), int(fields[4]), tuple(map(float, fields[6:10])), float(fields[15]), float(fields[13])
      )
  return labels


def geometry(lines):
  matrices = {words[0].rstrip(':'): np.array(words[1:], float) for line in lines if (words := line.split())}
  intrinsics = matrices['P2'].reshape(3, 4)[:, :3]
  rotation = (
    matrices['R_rect'].reshape(3, 3) @ matrices['Tr_velo_cam'].reshape(3, 4)[:, :3] @ matrices['Tr_imu_velo'].reshape(3, 4)[:, :3] @ np.diag([1, -1, -1])
  )
  return np.linalg.inv(intrinsics @ rotation), intrinsics[0, 0]


def captured_frame(path, frame_id, inverse, focal, imu):
  image = cv2.imread(str(path))
  if image is None:
    raise FileNotFoundError(path)
  height, width = image.shape[:2]
  image = cv2.copyMakeBorder(image, 0, height % 2, 0, width % 2, cv2.BORDER_REPLICATE)
  height, width = image.shape[:2]
  planes = cv2.cvtColor(image, cv2.COLOR_BGR2YUV_I420).ravel()
  y, u, v = np.split(planes, [height * width, height * width + height * width // 4])
  buf = SimpleNamespace(width=width, height=height, uv_offset=height * width, stride=width, data=np.concatenate((y, np.column_stack((u, v)).ravel())))
  view = resized_bgr(buf, *preview_size(width, height))
  return LensFrame(
    'road', frame_id, frame_id * 100_000_000, frame_id * 0.1, view, (width, height), inverse, (0.0, 0.0, 0.0, 1.65), focal, (max(0.0, imu[8]), -imu[22])
  )


class Detections:
  def __init__(self, model):
    self.model = model
    self.boxes = []

  def detect(self, image):
    self.boxes = self.model.detect(image)
    return self.boxes


def iou(box, reference):
  x, y, w, h = box
  left, top, right, bottom = reference
  overlap = max(0, min(x + w, right) - max(x, left)) * max(0, min(y + h, bottom) - max(y, top))
  return overlap / (w * h + (right - left) * (bottom - top) - overlap)


def match(boxes, tracks, frame, labels):
  """One-to-one matching by sensor-image IoU. No class filtering before matching."""
  predictions, pairs = [], []
  width, height = frame.size
  for idx, (kind, box) in enumerate(boxes):
    x, _, w, _ = box
    point = project(box, frame.size, frame.inverse, 1.65) if x >= 0 and x + w <= 1 else None
    row = next((r for r in tracks if point and r[0] == kind and math.dist(point, r[1:3]) < 1e-6), None)
    predictions.append((kind, row))
    for tid, label in labels.items():
      score = iou(box, np.asarray(label.box) / [width, height, width, height])
      if score >= 0.4:
        pairs.append((score, idx, tid))
  used, matched = set(), {}
  for _, idx, tid in sorted(pairs, reverse=True):
    if idx not in used and tid not in matched:
      used.add(idx)
      matched[tid] = predictions[idx]
  return matched


def movement(labels, imu, fid, tid):
  if fid < 12 or any(abs(g[8]) > 12 or abs(g[22]) > 0.045 for g in imu[fid - 12 : fid + 1]):
    return None
  history = [labels[f].get(tid) for f in range(fid - 12, fid + 1, 3)]
  if any(a is None or a.truncation > 0.5 or a.occlusion > 1 or not 1 <= a.forward <= 65 or abs(a.right) > 18 for a in history):
    return None
  f0, r0 = history[0].forward, history[0].right
  for t in range(fid - 11, fid + 1):
    yaw = -0.05 * (imu[t - 1][22] + imu[t][22])
    f = f0 - 0.05 * (imu[t - 1][8] + imu[t][8])
    f0, r0 = math.cos(yaw) * f + math.sin(yaw) * r0, -math.sin(yaw) * f + math.cos(yaw) * r0
  side, along = history[-1].right - r0, history[-1].forward - f0
  if abs(side) >= 1.1 and abs(along) <= 0.5 * abs(side):
    return 'crossing', side, along
  distance = math.hypot(side, along)
  if distance <= 0.45:
    return 'static', side, along
  if distance >= 1.2:
    return 'moving', side, along
  return None


def verdict(prediction, kind, group, side, along):
  if prediction is None:
    return 'missed', None
  detected, row = prediction
  if detected != kind:
    return 'wrong_class', None
  if row is None:
    return 'image_only', None
  heading = row[3]
  if heading is None:
    return 'unknown_direction', None
  if group == 'static':
    return 'false_arrow', heading
  if group == 'crossing':
    correct = side * math.sin(heading) > 0 and abs(math.sin(heading)) >= math.sqrt(0.5)
  else:
    correct = side * math.sin(heading) + along * math.cos(heading) >= math.sqrt(0.5) * math.hypot(side, along)
  return ('correct' if correct else 'wrong_direction'), heading


def replay(args, model):
  cohorts = json.loads(Path(__file__).with_name('scene_motion_frames.json').read_text())[args.cohort]
  kinds = {'Car': 'car', 'Van': 'car', 'Truck': 'truck', 'Cyclist': 'bicycle', 'Pedestrian': 'person'}
  rows = []
  detector = Detections(model)
  with ZipFile(args.labels) as lab, ZipFile(args.oxts) as gps, ZipFile(args.calib) as cal:
    for seq, frame_ids in cohorts.items():
      labels = labels_for(lab.read(f'training/label_02/{seq}.txt').decode().splitlines())
      imu = [list(map(float, line.split())) for line in gps.read(f'training/oxts/{seq}.txt').decode().splitlines()]
      inverse, focal = geometry(cal.read(f'training/calib/{seq}.txt').decode().splitlines())
      # Interleaved phases each own a tracker. Every original observation is
      # scored once, including the cold starts at the lower sampling cadence.
      lenses = [Lens('road', None) for _ in range(args.phases)]
      for fid in frame_ids:
        frame = captured_frame(args.images / seq / f'{fid:06d}.png', fid, inverse, focal, imu[fid])
        tracks, _ = lenses[(fid // 3) % args.phases].classify(frame, detector)
        matches = match(detector.boxes, tracks, frame, labels[fid])
        for tid, label in labels[fid].items():
          ref = movement(labels, imu, fid, tid) if label.kind in kinds else None
          if ref is None:
            continue
          group, side, along = ref
          result, heading = verdict(matches.get(tid), kinds[label.kind], group, side, along)
          rows.append(
            {
              'sequence': seq,
              'frame': fid,
              'track': tid,
              'group': group,
              'kind': label.kind,
              'side': side,
              'along': along,
              'direction': 'LtoR' if side > 0 else 'RtoL',
              'result': result,
              'heading': heading,
            }
          )
  return rows


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  for name in ('images', 'labels', 'oxts', 'calib'):
    parser.add_argument(f'--{name}', required=True, type=Path)
  parser.add_argument('--cohort', choices=('original', 'independent'), default='original')
  parser.add_argument('--detector', choices=('legacy', 'nano', 'small'), required=True)
  parser.add_argument('--threshold', type=float)
  parser.add_argument('--phases', choices=(1, 2), default=1, type=int)
  parser.add_argument('--observations', type=Path)
  args = parser.parse_args()
  if args.detector == 'legacy':
    model = RoadDetector()
  else:
    from openpilot.selfdrive.ui.onroad.scene_yolox import YoloDetector

    side, default = (416, 0.25) if args.detector == 'nano' else (640, 0.35)
    model = YoloDetector(args.threshold if args.threshold is not None else default, side)
  rows = replay(args, model)
  if args.observations:
    args.observations.write_text(json.dumps(rows, indent=2), encoding='utf-8')
  for group in ('crossing', 'static', 'moving'):
    counts = Counter(r['result'] for r in rows if r['group'] == group)
    print(group, sum(counts.values()), dict(sorted(counts.items())))
  print(
    'Correct crossings by class and direction:',
    sorted(Counter((r['kind'], r['direction']) for r in rows if r['group'] == 'crossing' and r['result'] == 'correct').items()),
  )


if __name__ == '__main__':
  main()
