"""Supervised lightweight MobileNetV2 paint model. Input arrays are produced by prepare_paint_candidate."""

import argparse
import hashlib
import json
from pathlib import Path
import random
import time

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F
from torchvision.models import MobileNet_V2_Weights, mobilenet_v2

from .prepare_paint_candidate import LABELS


MEAN = [123.675, 116.28, 103.53]
SCALE = [1 / 58.395, 1 / 57.12, 1 / 57.375]


def normalize(rgb):
  return ((rgb.astype(np.float32) - np.array(MEAN, np.float32)) * np.array(SCALE, np.float32)).transpose(2, 0, 1)


class UpBlock(nn.Module):
  def __init__(self, inputs, skip, out):
    super().__init__()
    channels = inputs + skip
    self.fuse = nn.Sequential(
      nn.Conv2d(channels, channels, 3, padding=1, groups=channels, bias=False),
      nn.BatchNorm2d(channels),
      nn.ReLU6(),
      nn.Conv2d(channels, out, 1, bias=False),
      nn.BatchNorm2d(out),
      nn.ReLU6(),
    )

  def forward(self, x, skip):
    return self.fuse(torch.cat((F.interpolate(x, scale_factor=2, mode='nearest'), skip), dim=1))


class PaintNet(nn.Module):
  def __init__(self, pretrained=False):
    super().__init__()
    self.encoder = mobilenet_v2(weights=MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None).features[:14]
    self.up8 = UpBlock(96, 32, 48)
    self.up4 = UpBlock(48, 24, 32)
    self.up2 = UpBlock(32, 16, 24)
    self.head = nn.Conv2d(24, len(LABELS), 1)

  def forward(self, image):
    x = image
    skips = []
    for i, m in enumerate(self.encoder):
      x = m(x)
      if i in (1, 3, 6):
        skips.append(x)
    return self.head(self.up2(self.up4(self.up8(x, skips[2]), skips[1]), skips[0]))


def sample_weights(rows):
  c = np.array([r['pixel_counts'] for r in rows])
  present = c > 3
  frequency = np.maximum(present.sum(0), 1)
  bonuses = np.minimum(6, np.sqrt(len(c) / frequency))
  image_weights = 1 + np.max(present[:, 1:] * bonuses[1:], axis=1)
  prob = image_weights / image_weights.sum()
  curbs = present[:, 4]
  if curbs.any():
    # Most real curb pixels lack an explicit RLMD label. Oversample the reviewed positive frames.
    prob = 0.88 * prob + 0.12 * curbs / curbs.sum()
  pixel_sum = c.sum(0)
  weights = np.clip(np.power(max(pixel_sum[0], 1) / np.maximum(pixel_sum, 1), 0.45), 1, 18)
  return prob, weights.astype(np.float32)


def loss_fn(logits, target, weights):
  logits = logits.float()
  ce = F.cross_entropy(logits, target, weight=weights, ignore_index=255)
  valid = target != 255
  probs = logits.softmax(1) * valid[:, None, :, :]
  truth = F.one_hot(target.masked_fill(~valid, 0), len(LABELS)).permute(0, 3, 1, 2) * valid[:, None, :, :]
  gt = truth.sum(dim=(0, 2, 3))[1:]
  dice = (2 * (probs * truth).sum(dim=(0, 2, 3))[1:] + 1) / (gt + probs.sum(dim=(0, 2, 3))[1:] + 1)
  return ce + 0.4 * ((1 - dice) * (gt > 0)).sum() / torch.clamp((gt > 0).sum(), min=1)


def main():
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument('data', type=Path)
  p.add_argument('output', type=Path)
  p.add_argument('--epochs', type=int, default=30)
  p.add_argument('--batch', type=int, default=8)
  p.add_argument('--seed', type=int, default=4381)
  p.add_argument('--threads', type=int, default=4)
  p.add_argument('--device', choices=['cpu', 'cuda'], default='cuda')
  args = p.parse_args()
  torch.set_num_threads(args.threads)
  random.seed(args.seed)
  rng = np.random.default_rng(args.seed)
  torch.manual_seed(args.seed)
  if args.device == 'cuda':
    torch.cuda.manual_seed_all(args.seed)
    torch.cuda.set_per_process_memory_fraction(0.30)
  torch.set_float32_matmul_precision('high')
  args.output.mkdir(parents=True, exist_ok=True)
  manifest_path = args.data / 'manifest.json'
  manifest = json.loads(manifest_path.read_text())
  rows = manifest['train']
  prob, weights = sample_weights(rows)
  xdata, ydata = [], []
  for r in rows:
    with np.load(args.data / r['data']) as a:
      xdata.append(a['image'])
      ydata.append(a['target'])
  xdata = np.array(xdata)
  ydata = np.array(ydata)
  model = PaintNet(pretrained=True).to(args.device, memory_format=torch.channels_last)
  opt = torch.optim.AdamW(
    [
      {'params': model.encoder.parameters(), 'lr': 0.00045},
      {'params': list(model.up8.parameters()) + list(model.up4.parameters()) + list(model.up2.parameters()) + list(model.head.parameters()), 'lr': 0.0015},
    ],
    weight_decay=0.0002,
  )
  sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.epochs, eta_min=0.00006)
  class_w = torch.tensor(weights, device=args.device)
  mean = torch.tensor(MEAN, device=args.device).reshape(1, 1, 1, 3)
  scale = torch.tensor(SCALE, device=args.device).reshape(1, 1, 1, 3)
  rows_per_epoch = int(np.ceil(len(rows) / args.batch)) * args.batch
  run = {
    'device': str(torch.cuda.get_device_name()) if args.device == 'cuda' else args.device,
    'seed': args.seed,
    'batch': args.batch,
    'epochs': args.epochs,
    'train_images': len(rows),
    'initialization': 'torchvision MobileNet_V2_Weights.IMAGENET1K_V1 (b0353104), encoder stages 0..13',
    'manifest_sha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
    'param_count': sum(p.numel() for p in model.parameters()),
    'labels': LABELS,
    'loss_by_epoch': [],
  }
  print(json.dumps(run), flush=True)
  for epoch in range(args.epochs):
    model.train()
    order = rng.choice(len(rows), size=rows_per_epoch, replace=True, p=prob)
    losses = []
    began = time.monotonic()
    for offset in range(0, len(order), args.batch):
      idx = order[offset : offset + args.batch]
      inp = torch.from_numpy(xdata[idx]).to(args.device).float()
      target = torch.from_numpy(ydata[idx]).to(args.device).long()
      if rng.random() < 0.5:
        inp = torch.flip(inp, (2,))
        target = torch.flip(target, (2,))
      # Keep hue intact because line/curb color carries semantics.
      gain = torch.tensor(rng.uniform(0.80, 1.20, len(idx)), device=args.device, dtype=torch.float32)[:, None, None, None]
      bias = torch.tensor(rng.uniform(-12, 12, len(idx)), device=args.device, dtype=torch.float32)[:, None, None, None]
      inp = ((inp * gain + bias).clamp(0, 255) - mean) * scale
      logits = model(inp.permute(0, 3, 1, 2))
      loss = loss_fn(logits, target, class_w)
      opt.zero_grad(set_to_none=True)
      loss.backward()
      torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
      opt.step()
      losses.append(loss.detach())
    sched.step()
    record = {'epoch': epoch + 1, 'loss': float(torch.stack(losses).mean()), 'seconds': round(time.monotonic() - began, 2)}
    run['loss_by_epoch'].append(record)
    print(record, flush=True)
    if (epoch + 1) % 5 == 0 or epoch + 1 == args.epochs:
      temp = args.output / 'paint.partial'
      torch.save({'state_dict': model.state_dict(), 'epoch': epoch + 1, 'manifest_sha256': run['manifest_sha256']}, temp)
      temp.replace(args.output / 'paint.pt')
      (args.output / 'train.json').write_text(json.dumps(run, indent=2))
  model.cpu().eval()
  with torch.inference_mode():
    torch.onnx.export(
      model,
      torch.zeros((1, 3, 256, 512)),
      str(args.output / 'paint-fp32.onnx'),
      dynamo=False,
      opset_version=13,
      input_names=['image'],
      output_names=['paint_logits'],
    )


if __name__ == '__main__':
  main()
