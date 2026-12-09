"""Write representative train-only NHWC real pixel inputs for the SNPE-1.x DLC quantizer."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import random

import cv2
import numpy as np

from ..carrot_mapping.hexagon_scene_replay import prepare


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--data", type=Path, required=True)
  parser.add_argument("--output", type=Path, required=True)
  parser.add_argument("--count", type=int, default=64)
  args = parser.parse_args()
  rows = json.loads((args.data / "train.json").read_text())
  validation = {r["id"].split("-")[0] for r in json.loads((args.data / "val.json").read_text())}
  if args.count < 5 or args.count > len(rows) or any(r["id"].split("-")[0] in validation for r in rows):
    raise ValueError("invalid sample count or training/validation overlap")
  random.Random(1210).shuffle(rows)
  chosen = {}
  for cls in (3, 2, 4, 1, 0):
    candidates = [r for r in rows if r["id"] not in chosen and any(b[0] == cls for b in r["boxes"])]
    chosen.update((r["id"], r) for r in candidates[: args.count // 5])
  for r in rows:
    if len(chosen) >= args.count:
      break
    chosen[r["id"]] = r
  spec = {
    "input_size": (416, 416),
    "roi": (0, 0, 1, 1),
    "resize": "letterbox_top_left_114",
    "color": "BGR",
    "input_layout": "NHWC",
    "mean": [0, 0, 0],
    "scale": [1, 1, 1],
  }
  args.output.mkdir(parents=True, exist_ok=False)
  records = []
  for name, row in chosen.items():
    src = (args.data / "train" / (name + ".jpg")).read_bytes()
    if hashlib.sha256(src).hexdigest() != row["image_sha256"]:
      raise ValueError("image hash mismatch")
    image = cv2.imdecode(np.frombuffer(src, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (720, 1280):
      raise ValueError("wrong BDD source dimensions")
    tensor, _, _ = prepare(image, spec)
    raw = tensor.astype("<f4", copy=False).tobytes()
    (args.output / (name + ".raw")).write_bytes(raw)
    records.append(
      {"id": name, "raw_sha256": hashlib.sha256(raw).hexdigest(), "image_sha256": row["image_sha256"], "labels": dict(Counter(b[0] for b in row["boxes"]))}
    )
  (args.output / "input_list.txt").write_text("".join(r["id"] + ".raw\n" for r in records))
  (args.output / "calibration.json").write_text(
    json.dumps({"source": "BDD100K train", "input": "BGR float32 little-endian NHWC 1x416x416x3", "range": [0, 255], "records": records}, indent=2)
  )
  print(len(records), "training frames")


if __name__ == "__main__":
  main()
