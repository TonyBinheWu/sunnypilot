"""Offline BDD100K YOLOX-Nano experiment. Requires PyTorch and upstream YOLOX 0.3.0.

Provide train/ and val/ directories with paired BDD100K per-image JSON and JPG
files. The official COCO Nano checkpoint initializes all heads. Save the candidate
outside the vehicle checkout; evaluate with the display detector's threshold/NMS.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

import cv2
import numpy as np
import torch
from yolox.exp import get_exp

from openpilot.selfdrive.ui.onroad.scene_yolox import NAMES, ROAD_INPUT, ROAD_THRESHOLD, box_overlap, decode, output_grid, padded_input


BDD_CLASSES = {'person': 0, 'pedestrian': 0, 'rider': 0, 'bike': 1, 'bicycle': 1, 'car': 2, 'motor': 3,
               'motorcycle': 3, 'bus': 5, 'truck': 7, 'traffic light': 9}


class RoadImages:
  def __init__(self, folder):
    self.paths = sorted(folder.glob('*.json'))
    if not self.paths:
      raise ValueError(f'No annotations under {folder}')

  def __len__(self):
    return len(self.paths)

  def __getitem__(self, index):
    path = self.paths[index]
    record = json.loads(path.read_text())
    image = cv2.imread(str(path.with_suffix('.jpg')))
    if image is None:
      raise ValueError(f'Missing image for {path}')
    height, width = image.shape[:2]
    canvas, (w, h) = padded_input(image, ROAD_INPUT)
    objects = record['frames'][0]['objects'] if 'frames' in record else record['labels']
    labels = []
    for obj in objects:
      cls = BDD_CLASSES.get(obj['category'])
      if cls is None or 'box2d' not in obj:
        continue
      box = obj['box2d']
      x1, x2 = np.clip([box['x1'], box['x2']], 0, width) * w / width
      y1, y2 = np.clip([box['y1'], box['y2']], 0, height) * h / height
      if x2 > x1 and y2 > y1:
        labels.append((cls, (x1+x2)/2, (y1+y2)/2, x2-x1, y2-y1))
    return torch.from_numpy(canvas.transpose(2, 0, 1).copy()), torch.tensor(labels).float().reshape(-1, 5)


@torch.inference_mode()
def evaluate(model, samples, device):
  grid, strides = output_grid(ROAD_INPUT)
  counts = {kind: Counter(tp=0, fp=0, fn=0) for kind in NAMES.values()}
  model.eval()
  for image, labels in samples:
    prediction = model(image[None].to(device).float()).cpu().numpy()
    unmatched = [(NAMES[int(cls)], (x-w/2, y-h/2, x+w/2, y+h/2)) for cls, x, y, w, h in labels.tolist()]
    for det in decode(prediction, grid, strides, ROAD_THRESHOLD, include_signals=True):
      kind = det['kind']
      score, idx = max(((box_overlap(det['box'], box)[0], i) for i, (k, box) in enumerate(unmatched) if k == kind), default=(0, -1))
      if score >= .5:
        counts[kind]['tp'] += 1
        unmatched.pop(idx)
      else:
        counts[kind]['fp'] += 1
    for kind, _ in unmatched:
      counts[kind]['fn'] += 1
  return counts


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--data', required=True, type=Path)
  parser.add_argument('--weights', required=True, type=Path)
  parser.add_argument('--output', required=True, type=Path)
  parser.add_argument('--epochs', type=int, default=4)
  args = parser.parse_args()
  if args.epochs < 1:
    parser.error('--epochs must be positive')
  train_ids = {p.stem for p in (args.data/'train').glob('*.json')}
  if any(p.stem in train_ids for p in (args.data/'val').glob('*.json')):
    parser.error('Train and validation images overlap')
  torch.manual_seed(1208)
  cv2.setNumThreads(1)
  train, val = (RoadImages(args.data/split) for split in ('train', 'val'))
  device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
  model = get_exp(None, 'yolox-nano').get_model().to(device)
  model.load_state_dict(torch.load(args.weights, map_location='cpu', weights_only=True)['model'])
  model.head.decode_in_inference = False
  before = evaluate(model, val, device)
  model.requires_grad_(False)
  for layer in (model.head.cls_preds, model.head.reg_preds, model.head.obj_preds):
    layer.requires_grad_(True)
  optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=2e-4)
  model.train()
  for layer in model.modules():
    if isinstance(layer, torch.nn.BatchNorm2d):
      layer.eval()
  for _ in range(args.epochs):
    for indices in torch.randperm(len(train)).split(8):
      images, labels = zip(*(train[int(i)] for i in indices), strict=True)
      targets = torch.nn.utils.rnn.pad_sequence(labels, batch_first=True).to(device)
      loss = model(torch.stack(images).to(device).float(), targets)['total_loss']
      if not torch.isfinite(loss):
        raise ValueError('Non-finite training loss')
      optimizer.zero_grad(set_to_none=True)
      loss.backward()
      optimizer.step()
  after = evaluate(model, val, device)
  args.output.mkdir(parents=True, exist_ok=True)
  torch.save({'model': model.state_dict()}, args.output/'candidate.pth')
  metrics = dict(train=len(train), validation=len(val), epochs=args.epochs, threshold=ROAD_THRESHOLD, iou=.5, before=before, after=after)
  (args.output/'metrics.json').write_text(json.dumps(metrics, indent=2))
  print(json.dumps(metrics))


if __name__ == '__main__':
  main()
