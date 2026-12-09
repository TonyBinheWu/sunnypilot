"""Train and export a five-class YOLOX-Tiny research candidate from manual BDD100K labels."""

import argparse
import hashlib
import json
from pathlib import Path
import random
import sys

import cv2
import numpy as np
import torch

from .prepare_scene_five import LABELS


COCO_SHA = "9de513de589ac98bb92d3bca53b5af7b9acfa9b0bacb831f7999d0f7afaee8f0"


def build(upstream, weights):
  sys.path.insert(0, str(upstream.resolve()))
  from yolox.exp import get_exp

  exp = get_exp(None, "yolox-tiny")
  exp.num_classes = len(LABELS)
  model = exp.get_model()
  if hashlib.sha256(weights.read_bytes()).hexdigest() != COCO_SHA:
    raise ValueError("unrecognized official YOLOX-Tiny COCO initialization")
  params = torch.load(weights, map_location="cpu", weights_only=True)["model"]
  # Reuse car, person and light logits as starting points. RGB states get distinct trainable heads.
  for key in model.state_dict():
    if key.startswith("head.cls_preds."):
      params[key] = params[key][[2, 0, 9, 9, 9]].clone()
  model.load_state_dict(params, strict=True)
  model.head.decode_in_inference = False
  return model


def read_sample(path, row, flip, crop=None):
  data = path.read_bytes()
  if hashlib.sha256(data).hexdigest() != row["image_sha256"]:
    raise ValueError("training frame hash mismatch")
  image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
  if image is None or image.shape[:2] != (720, 1280):
    raise ValueError("wrong BDD source size")
  x0, y0, width, height = crop or (0, 0, 1280, 720)
  image = image[y0 : y0 + height, x0 : x0 + width]
  if flip:
    image = cv2.flip(image, 1)
  scale = min(416 / width, 416 / height)
  resized = int(width * scale), int(height * scale)
  canvas = np.full((416, 416, 3), 114, np.uint8)
  cv2.resize(image, resized, dst=canvas[: resized[1], : resized[0]], interpolation=cv2.INTER_LINEAR)
  labels = []
  for k, x1, y1, x2, y2 in row["boxes"]:
    x1, y1 = max(0, x1 - x0), max(0, y1 - y0)
    x2, y2 = min(width, x2 - x0), min(height, y2 - y0)
    if x1 >= x2 or y1 >= y2:
      continue
    if flip:
      x1, x2 = width - x2, width - x1
    labels.append((k, (x1 + x2) * 0.5 * scale, (y1 + y2) * 0.5 * scale, (x2 - x1) * scale, (y2 - y1) * scale))
  return torch.from_numpy(canvas.transpose(2, 0, 1).copy()), torch.tensor(labels, dtype=torch.float32).reshape(-1, 5)


def fit(rows, data, model, device, epochs, batch, seed):
  torch.manual_seed(seed)
  rng = random.Random(seed)
  model.to(device)
  model.backbone.requires_grad_(False)
  model.backbone.eval()
  model.head.train()
  for layer in model.head.modules():
    if isinstance(layer, torch.nn.BatchNorm2d):
      layer.eval()  # preserve pretrained normalization with small, scene-correlated batches
  # Freeze the feature extractor. Cache its exact float32 output for original and horizontally mirrored training examples.
  features, targets, sampling = [], [], []
  with torch.no_grad():
    for flip in (False, True):
      for i in range(0, len(rows), batch):
        group = rows[i : i + batch]
        images, boxes = zip(*(read_sample(data / (row["id"] + ".jpg"), row, flip) for row in group), strict=True)
        pyramid = model.backbone(torch.stack(images).to(device).float())
        for j, row in enumerate(group):
          samples = 4 if any(b[0] == 3 for b in row["boxes"]) else 1
          sampling.extend([len(features)] * samples)
          features.append([level[j].detach().cpu().clone() for level in pyramid])
          targets.append(boxes[j])
  optimizer = torch.optim.AdamW(model.head.parameters(), lr=1.5e-4, weight_decay=1e-4)
  losses = []
  for epoch in range(epochs):
    rng.shuffle(sampling)
    total, n = 0.0, 0
    for start in range(0, len(sampling), batch):
      indices = sampling[start : start + batch]
      pyramid = [torch.stack([features[i][k] for i in indices]).to(device) for k in range(3)]
      labels = torch.nn.utils.rnn.pad_sequence([targets[i] for i in indices], batch_first=True).to(device)
      loss, *_ = model.head(pyramid, labels)
      if not torch.isfinite(loss):
        raise ValueError("nonfinite supervised detection loss")
      optimizer.zero_grad(set_to_none=True)
      loss.backward()
      torch.nn.utils.clip_grad_norm_(model.head.parameters(), 10)
      optimizer.step()
      total += loss.item() * len(indices)
      n += len(indices)
    losses.append(total / n)
    print(f"epoch {epoch + 1}/{epochs} loss={losses[-1]:.4f}", flush=True)
  return losses


def refine(rows, data, model, device, epochs, batch, seed):
  """Use complete-frame supervision plus a lamp-centred crop that preserves all intersecting annotated boxes."""
  torch.manual_seed(seed)
  rng = random.Random(seed)
  model.to(device).train()
  for layer in model.modules():
    if isinstance(layer, torch.nn.BatchNorm2d):
      layer.eval()
  samples = []
  for row in rows:
    path = data / (row["id"] + ".jpg")
    samples.append(read_sample(path, row, False))
    lights = [box for box in row["boxes"] if box[0] >= 2]
    if lights:
      _, x1, y1, x2, y2 = rng.choice(lights)
      side = rng.choice((544, 640, 704))
      x0 = round(np.clip((x1 + x2) / 2 - side * rng.uniform(0.3, 0.7), 0, 1280 - side))
      y0 = round(np.clip((y1 + y2) / 2 - side * rng.uniform(0.3, 0.7), 0, 720 - side))
      samples.append(read_sample(path, row, rng.random() < 0.5, (x0, y0, side, side)))
    else:
      samples.append(read_sample(path, row, True))
  optimizer = torch.optim.AdamW([{"params": model.backbone.parameters(), "lr": 5e-5}, {"params": model.head.parameters(), "lr": 1.2e-4}], weight_decay=1e-4)
  indices = list(range(len(samples)))
  losses = []
  for epoch in range(epochs):
    rng.shuffle(indices)
    total = 0.0
    for start in range(0, len(indices), batch):
      group = indices[start : start + batch]
      images, targets = zip(*(samples[i] for i in group), strict=True)
      images = torch.stack(images).to(device).float()
      targets = torch.nn.utils.rnn.pad_sequence(targets, batch_first=True).to(device)
      loss = model(images, targets)["total_loss"]
      if not torch.isfinite(loss):
        raise ValueError("nonfinite supervised detection loss")
      optimizer.zero_grad(set_to_none=True)
      loss.backward()
      torch.nn.utils.clip_grad_norm_(model.parameters(), 10)
      optimizer.step()
      total += loss.item() * len(group)
    losses.append(total / len(indices))
    print(f"refine epoch {epoch + 1}/{epochs} loss={losses[-1]:.4f}", flush=True)
  return losses


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  for name in ("data", "upstream", "weights", "out"):
    parser.add_argument("--" + name, type=Path, required=True)
  parser.add_argument("--epochs", type=int, default=8)
  parser.add_argument("--batch", type=int, default=8)
  parser.add_argument("--seed", type=int, default=1209)
  parser.add_argument("--refine-from", type=Path, help="prior five-class checkpoint for full-network refinement with supervised crops")
  args = parser.parse_args()
  if args.epochs < 1 or args.batch < 1:
    parser.error("positive epochs and batch required")
  cv2.setNumThreads(1)
  rows = json.loads((args.data / "train.json").read_text())
  val = json.loads((args.data / "val.json").read_text())
  if {r["id"].split("-")[0] for r in rows} & {r["id"].split("-")[0] for r in val}:
    raise ValueError("overlapping train/val clip prefixes")
  if {b[0] for r in rows for b in r["boxes"]} != set(range(5)):
    raise ValueError("all five classes require training labels")
  device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
  if device.type == "cuda":
    torch.cuda.set_per_process_memory_fraction(0.32)
  model = build(args.upstream, args.weights)
  if args.refine_from:
    source = torch.load(args.refine_from, map_location="cpu", weights_only=True)
    if tuple(source["classes"]) != tuple(LABELS):
      raise ValueError("refinement checkpoint has different labels/order")
    model.load_state_dict(source["model"], strict=True)
  args.out.mkdir(parents=True, exist_ok=False)
  train = refine if args.refine_from else fit
  losses = train(rows, args.data / "train", model, device, args.epochs, args.batch, args.seed)
  model.cpu().eval()
  checkpoint = args.out / "five-tiny.pth"
  torch.save({"model": model.state_dict(), "classes": LABELS}, checkpoint)
  onnx = args.out / "five-tiny.onnx"
  torch.onnx.export(
    model, torch.zeros((1, 3, 416, 416)), onnx, input_names=["images"], output_names=["raw_heads"], opset_version=12, dynamo=False, do_constant_folding=True
  )
  info = {
    "model": "YOLOX-Tiny",
    "classes": LABELS,
    "output": "raw YOLOX offsets, sigmoid objectness, five sigmoid class scores",
    "input": ["images", [1, 3, 416, 416], "float32", "BGR 0-255 top-left letterbox 114"],
    "output_name": "raw_heads",
    "output_shape": [1, 3549, 10],
    "onnx_sha256": hashlib.sha256(onnx.read_bytes()).hexdigest(),
    "checkpoint_sha256": hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
    "initial_sha256": COCO_SHA,
    "refinement_checkpoint_sha256": hashlib.sha256(args.refine_from.read_bytes()).hexdigest() if args.refine_from else None,
    "regimen": "full network, complete images plus supervised crops" if args.refine_from else "head only, complete images and flips",
    "epochs": args.epochs,
    "seed": args.seed,
    "batch": args.batch,
    "train": len(rows),
    "val": len(val),
    "loss": losses,
    "labels_sha256": {split: hashlib.sha256((args.data / (split + ".json")).read_bytes()).hexdigest() for split in ("train", "val")},
  }
  (args.out / "export.json").write_text(json.dumps(info, indent=2))
  print(json.dumps(info), flush=True)


if __name__ == "__main__":
  main()
