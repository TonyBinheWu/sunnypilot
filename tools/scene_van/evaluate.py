"""Evaluate the released CPU graph, independently of the training framework."""
import argparse
from collections import Counter, defaultdict
import csv
import io
from pathlib import Path
import random
import time
from types import SimpleNamespace
from urllib.request import urlopen
from zipfile import ZipFile

import cv2
import numpy as np
from PIL import Image

from openpilot.selfdrive.ui.onroad.scene_objects import RoadDetector, preview_size, resized_bgr
from openpilot.selfdrive.ui.onroad.scene_van import CameraPixels, VanClassifier, candidates, is_van


HERE = Path(__file__).resolve().parent


def open_images(classifier, cache):
  for name in ('open_images.csv', 'open_images_traffic.csv', 'open_images_external.csv'):
    counts = Counter()
    with (HERE/name).open(encoding='utf-8', newline='') as file:
      for row in csv.DictReader(file):
        if row.get('partition') == 'train':
          continue
        label, ident = row['label'], row['image_id']
        if 'partition' in row:
          patch = cv2.imread(str(cache/'oi'/f'{ident}_{label}.jpg'))
        else:
          url = 'https://s3.amazonaws.com/open-images-dataset/{source_split}/{image_id}.jpg'.format_map(row)
          with urlopen(url, timeout=30) as response, Image.open(io.BytesIO(response.read())) as source:
            image = source.convert('RGB')
          box = [int(float(row[k])*n) for k, n in zip(('xmin', 'ymin', 'xmax', 'ymax'), image.size*2, strict=True)]
          patch = np.ascontiguousarray(np.asarray(image.crop(box))[:, :, ::-1])
        counts['tested', label] += 1
        if is_van(label.lower(), classifier.score(patch)):
          counts['called', label] += 1
    print(name, dict(sorted(counts.items())))


def track_samples(labels):
  all_boxes = defaultdict(list)
  tracks = defaultdict(lambda: defaultdict(list))
  with ZipFile(labels) as archive:
    for name in archive.namelist():
      if not name.endswith('.txt'):
        continue
      sequence = Path(name).stem
      for line in archive.read(name).decode().splitlines():
        frame, track, kind, truncated, occluded, _, *rest = line.split()
        x, y, x1, y1 = map(float, rest[:4])
        if (kind not in ('Car', 'Van', 'Truck') or float(truncated) > .15 or int(occluded) > 1
            or x1-x < 72 or y1-y < 24):
          continue
        key = sequence, int(frame)
        row = (kind, track, (x, y, x1, y1))
        all_boxes[key].append(row)
        tracks[kind][sequence, track].append((key, row))
  chosen = defaultdict(list)
  rng = random.Random(1775)
  for kind, pool in tracks.items():
    indices = list(pool)
    rng.shuffle(indices)
    for i in indices[:{'Car': 230, 'Van': 125, 'Truck': 100}[kind]]:
      key, row = rng.choice(pool[i])
      chosen[key].append(row)
  return chosen, all_boxes


def nv12_frame(image):
  h, w = (s - s%2 for s in image.shape[:2])
  planar = cv2.cvtColor(image[:h, :w], cv2.COLOR_BGR2YUV_I420).reshape(-1)
  y, u, v = np.split(planar, (w*h, w*h*5//4))
  uv = np.column_stack((u, v)).reshape(-1)
  buf = SimpleNamespace(width=w, height=h, stride=w, uv_offset=w*h, data=np.concatenate((y, uv)).tobytes(), frame_id=1)
  return CameraPixels.capture(buf, 1, 2)


def iou(a, b):
  x, y, w, h = a
  xx, yy, ww, hh = b
  overlap = max(0., min(x+w, xx+ww)-max(x, xx))*max(0., min(y+h, yy+hh)-max(y, yy))
  return overlap/(w*h+ww*hh-overlap) if overlap else 0.


def kitti(classifier, labels, images, detector):
  chosen, all_boxes = track_samples(labels)
  measures = defaultdict(Counter)
  for key, tracks in chosen.items():
    seq, frame = key
    path = images/seq/f'{frame:06}.png'
    source = nv12_frame(cv2.imread(str(path)))
    w, h = source.width, source.height
    detections = detector.detect(resized_bgr(source, *preview_size(w, h)))
    scores = {i: classifier.score(source.crop(bounds)) for _, i, bounds in candidates((h, w), detections)}
    # Compare all eligible crops (the original benchmark) with the actual per-lens
    # rotating budget. Replay time starts fresh for each independent image.
    picture = SimpleNamespace(name='road', stamp=time.monotonic(), frame=source.frame, boot_eof=source.eof, source=source)
    displayed = classifier.refine(picture, detections)
    for sample, rows in [('one per track', tracks), ('all appearances in selected images', all_boxes[key])]:
      for kind, track, (x, y, x1, y1) in rows:
        measures[sample]['sampled', kind] += 1
        box = x/w, y/h, (x1-x)/w, (y1-y)/h
        overlap, index = max(((iou(box, b), i) for i, (k, b) in enumerate(detections) if k in ('bus', 'car', 'truck')), default=(0., -1))
        if overlap >= .5:
          measures[sample]['detected', kind] += 1
          if index in scores:
            measures[sample]['admitted', kind] += 1
            if is_van(detections[index][0], scores[index], detections[index][1]):
              measures[sample]['called', kind] += 1
              print(sample, seq, frame, track, kind, round(scores[index], 4))
            if displayed[index][0] == 'van':
              measures[sample]['scheduled', kind] += 1
  for sample, counts in measures.items():
    print(sample, dict(sorted(counts.items())))


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--open-images-cache', type=Path, help='cache from train.py; also download the 192 additional test images')
  parser.add_argument('--kitti-labels', type=Path, help='official data_tracking_label_2.zip')
  parser.add_argument('--kitti-images', type=Path, help='extracted tracking training/image_02 directory')
  parser.add_argument('--detector', choices=('nano', 'quality', 'legacy'), default='nano',
                      help='replay the pinned CPU or eGPU graph on CPU, or compare EfficientDet-Lite0')
  args = parser.parse_args()
  if bool(args.kitti_labels) != bool(args.kitti_images):
    parser.error('Pass both KITTI labels and image directory')
  classifier = VanClassifier()
  if args.open_images_cache:
    open_images(classifier, args.open_images_cache)
  if args.kitti_labels:
    if args.detector == 'legacy':
      detector = RoadDetector()
    else:
      from openpilot.selfdrive.ui.onroad.scene_yolox import CPU_THRESHOLD, GPU_THRESHOLD, INPUT, QUALITY_INPUT, YoloDetector
      detector = YoloDetector(GPU_THRESHOLD, QUALITY_INPUT) if args.detector == 'quality' else YoloDetector(CPU_THRESHOLD, INPUT)
    kitti(classifier, args.kitti_labels, args.kitti_images, detector)


if __name__ == '__main__':
  main()
