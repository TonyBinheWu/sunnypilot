"""Compare road-paint mask resolutions against original RLMD validation labels."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np


# RGB palette for the separately annotated classes in RLMD classes.csv.
CLASSES = {
  "double_yellow": (112, 146, 190), "double_white": (136, 0, 21), "dashed_white": (181, 230, 29),
  "box_junction": (255, 242, 0), "channelizing_line": (255, 204, 153),
  "crosswalk": (34, 117, 76), "stop_line": (61, 72, 204),
}
WIDTHS = (128, 256)


def compare(directory):
  paths = sorted(directory.glob("*.png"))
  if not paths:
    raise ValueError("no RLMD validation PNGs found")
  n = len(CLASSES) + 1
  counts = {w: np.zeros((n, n), dtype=np.int64) for w in WIDTHS}
  images = np.zeros(n, dtype=np.int64)
  for path in paths:
    img = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    if img is None:
      raise ValueError(f"invalid label image: {path.name}")
    roi = img[img.shape[0] // 2:]
    b, g, r = cv2.split(roi)
    packed = (r.astype(np.uint32) << 16) | (g.astype(np.uint32) << 8) | b
    labels = np.zeros(roi.shape[:2], np.uint8)
    for i, (red, green, blue) in enumerate(CLASSES.values(), 1):
      labels[packed == (red << 16 | green << 8 | blue)] = i
    images[np.unique(labels)] += 1
    for width in WIDTHS:
      coarse = cv2.resize(labels, (width, width // 2), interpolation=cv2.INTER_NEAREST_EXACT)
      restored = cv2.resize(coarse, (labels.shape[1], labels.shape[0]), interpolation=cv2.INTER_NEAREST_EXACT)
      counts[width] += np.bincount((n * labels + restored).ravel(), minlength=n*n).reshape(n, n)
  metrics = {}
  for width, matrix in counts.items():
    per_class = {}
    for i, name in enumerate(CLASSES, 1):
      intersection = int(matrix[i, i])
      union = int(matrix[i].sum() + matrix[:, i].sum() - intersection)
      per_class[name] = {"images": int(images[i]), "iou": intersection / union if union else None}
    metrics[f"{width}x{width // 2}"] = per_class
  return {"images": len(paths), "roi": "lower half", "metrics": metrics}


if __name__ == "__main__":
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("labels", type=Path, help="directory of original RLMD RGB validation label PNGs")
  print(json.dumps(compare(parser.parse_args().labels), indent=2))
