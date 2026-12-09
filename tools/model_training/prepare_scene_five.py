"""Collect a reproducible research subset of the original BDD100K train/val annotations."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import functools
import hashlib
import json
from pathlib import Path
import random
import re
import threading
import time

import requests


DATA = "https://huggingface.co/datasets/dronefreak/BDD100K"
REV = "876b2f5143fad994de9253480464d1cc115109d6"
LABELS = ("vehicle", "pedestrian", "tl_red", "tl_yellow", "tl_green")
VEHICLES = {"car", "truck", "bus", "train", "bike", "bicycle", "motor", "motorcycle"}
SESSIONS = threading.local()


def get(url):
  if not hasattr(SESSIONS, "http"):
    SESSIONS.http = requests.Session()
  for attempt in range(5):
    response = SESSIONS.http.get(url, timeout=40)
    if response.status_code not in (429, 500, 502, 503, 504):
      response.raise_for_status()
      return response.content
    time.sleep(min(60, int(response.headers.get("Retry-After", 2**attempt))))
  response.raise_for_status()


def boxes(record):
  found = []
  for obj in record["frames"][0]["objects"]:
    kind = obj["category"]
    if kind == "traffic light":
      color = obj.get("attributes", {}).get("trafficLightColor")
      if color not in ("red", "yellow", "green"):
        return None  # do not train a visible unknown/off lamp as a negative
      label = "tl_" + color
    elif kind in VEHICLES:
      label = "vehicle"
    elif kind in ("person", "pedestrian"):
      label = "pedestrian"  # a separate BDD rider label is not a pedestrian
    else:
      continue
    box = obj.get("box2d")
    if not box:
      return None
    coords = [box[k] for k in ("x1", "y1", "x2", "y2")]
    if not (0 <= coords[0] < coords[2] <= 1280 and 0 <= coords[1] < coords[3] <= 720):
      return None
    found.append([LABELS.index(label), *coords])
  return found


def local_get(path, url):
  if not path.exists():
    data = get(url)
    tmp = path.with_suffix(path.suffix + ".partial")
    tmp.write_bytes(data)
    tmp.replace(path)
  return path.read_bytes()


def label_row(item, *, folder):
  path = item["path"]
  name = Path(path).stem
  data = local_get(folder / (name + ".json"), f"{DATA}/resolve/{REV}/{path}")
  blob = b"blob " + str(len(data)).encode() + b"\0" + data
  if hashlib.sha1(blob).hexdigest() != item["oid"]:
    raise ValueError(f"pinned label blob mismatch: {name}")
  record = json.loads(data)
  if record["name"].removesuffix(".jpg") != name:
    raise ValueError("BDD label filename mismatch")
  labels = boxes(record)
  if labels is None:
    return None
  return {
    "id": name,
    "boxes": labels,
    "label_blob": item["oid"],
    "image_url": f"{DATA}/resolve/{REV}/" + path.replace("data/labels/100k/", "data/images_100k/100k/").removesuffix(".json") + ".jpg",
  }


def build(root, workers, count):
  train_groups = set()
  report = {}
  for split, limit in (("train", count), ("val", max(32, count // 3))):
    folder = root / split
    folder.mkdir(parents=True, exist_ok=True)
    # One original BDD image comes from one clip; additionally disallow shared name prefixes across splits.
    listing = json.loads(get(f"https://huggingface.co/api/datasets/dronefreak/BDD100K/tree/{REV}/data/labels/100k/{split}/shard_000?limit=1000"))
    listing = [r for r in listing if r["path"].endswith(".json") and Path(r["path"]).stem.split("-")[0] not in train_groups]
    random.Random(1209).shuffle(listing)
    with ThreadPoolExecutor(max_workers=workers) as pool:
      rows = [r for r in pool.map(functools.partial(label_row, folder=folder), listing) if r is not None]
    selected, used = [], set()
    for label in ("tl_yellow", "tl_red", "tl_green", "pedestrian"):
      candidates = [r for r in rows if any(b[0] == LABELS.index(label) for b in r["boxes"])]
      for r in [r for r in candidates if r["id"] not in used][: limit // 6]:
        selected.append(r)
        used.add(r["id"])
    for r in rows:
      if len(selected) >= limit:
        break
      if r["id"] not in used:
        selected.append(r)
        used.add(r["id"])
    if not selected or len(selected) < limit:
      raise ValueError(f"insufficient eligible frames for {split}")

    def download(row, folder=folder):
      data = local_get(folder / (row["id"] + ".jpg"), row["image_url"])
      row["image_sha256"] = hashlib.sha256(data).hexdigest()
      if not data.startswith(b"\xff\xd8"):
        raise ValueError(f"not a JPEG: {row['id']}")

    with ThreadPoolExecutor(max_workers=workers) as pool:
      list(pool.map(download, selected))
    if split == "train":
      train_groups.update(r["id"].split("-")[0] for r in selected)
    (root / (split + ".json")).write_text(json.dumps(selected), encoding="utf-8")
    counts = Counter(LABELS[b[0]] for r in selected for b in r["boxes"])
    report[split] = {"images": len(selected), "objects": dict(counts)}
    print(split, report[split], flush=True)
  (root / "source.json").write_text(
    json.dumps({"dataset": DATA, "revision": REV, "labels": LABELS, "selection": "colour-enriched pinned shard_000", **report}, indent=2)
  )


def restore(manifests, destination, workers):
  """Restore the exact private split using the pinned public image, original box annotation and both digests."""
  by_split = {}
  for split in ("train", "val"):
    manifest = (manifests / (split + ".json")).read_bytes()
    rows = json.loads(manifest)
    if not rows or len({r["id"] for r in rows}) != len(rows):
      raise ValueError(f"empty or duplicate images in {split}")
    by_split[split] = manifest, rows
  if {r["id"].split("-")[0] for r in by_split["train"][1]} & {r["id"].split("-")[0] for r in by_split["val"][1]}:
    raise ValueError("overlapping train/val clip prefixes")

  for split, (manifest, rows) in by_split.items():
    folder = destination / split
    folder.mkdir(parents=True, exist_ok=True)
    prefix = f"{DATA}/resolve/{REV}/data/images_100k/100k/{split}/"

    def restore_row(row, folder=folder, prefix=prefix):
      name, url = row["id"], row["image_url"]
      if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{8}", name) or not re.fullmatch(re.escape(prefix) + r"shard_[0-9]+/" + name + r"\.jpg", url):
        raise ValueError("expected a pinned BDD image URL matching split and identifier")
      img = local_get(folder / (name + ".jpg"), url)
      if hashlib.sha256(img).hexdigest() != row["image_sha256"] or not img.startswith(b"\xff\xd8"):
        raise ValueError(f"image hash mismatch: {name}")
      ann_url = url.replace("/data/images_100k/100k/", "/data/labels/100k/").removesuffix(".jpg") + ".json"
      ann = local_get(folder / (name + ".json"), ann_url)
      blob = b"blob " + str(len(ann)).encode() + b"\0" + ann
      record = json.loads(ann)
      if hashlib.sha1(blob).hexdigest() != row["label_blob"] or record["name"].removesuffix(".jpg") != name or boxes(record) != row["boxes"]:
        raise ValueError(f"original label or box mismatch: {name}")

    with ThreadPoolExecutor(max_workers=workers) as pool:
      list(pool.map(restore_row, rows))
    (destination / (split + ".json")).write_bytes(manifest)


if __name__ == "__main__":
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("--output", type=Path, required=True)
  parser.add_argument("--workers", type=int, default=8)
  parser.add_argument("--train-images", type=int, default=256)
  parser.add_argument("--restore-manifests", type=Path, help="folder containing exact prior train.json and val.json manifests")
  args = parser.parse_args()
  if args.restore_manifests:
    restore(args.restore_manifests, args.output, args.workers)
  else:
    build(args.output, args.workers, args.train_images)
