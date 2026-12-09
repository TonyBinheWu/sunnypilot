"""Prepare privately held, author-split RLMD pairs for a seven-class painted-marking experiment."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path

import cv2
import numpy as np
from PIL import Image


LABELS = ['background', 'double_yellow', 'double_white', 'dashed_white', 'red_yellow_curb', 'gore_area', 'stop_line']
# stu9113611/RLMD classes.csv, RGB in source ID order. Undesignated colors are ignored.
PALETTE = [
  (0, 0, 0),
  (255, 242, 0),
  (34, 117, 76),
  (61, 72, 204),
  (237, 28, 36),
  (163, 73, 164),
  (185, 122, 87),
  (136, 0, 21),
  (112, 146, 190),
  (181, 230, 29),
  (153, 217, 234),
  (158, 159, 76),
  (121, 138, 134),
  (41, 64, 96),
  (7, 102, 146),
  (247, 153, 255),
  (255, 204, 153),
  (155, 255, 153),
  (255, 153, 173),
  (230, 224, 147),
  (35, 27, 87),
  (193, 158, 155),
  (109, 29, 78),
  (3, 164, 204),
  (175, 157, 185),
]
LUT = np.zeros(256, np.uint8)
LUT[[5, 6, 255]] = 255  # Single yellow/red lines do not establish a painted curb.
LUT[[8, 7, 9]] = [1, 2, 3]
LUT[[1, 16]] = 5  # Painted box-junction and channelizing pixels only; no polygon fill.
LUT[[2, 3]] = 6  # The requested crosswalk / stop-line group.


def nearest(image, size):
  return cv2.resize(image, size, interpolation=cv2.INTER_NEAREST_EXACT)


def prepare_one(job):
  s, stem, rgb_path, label_path, curb_dir, out = job
  with Image.open(rgb_path) as image, Image.open(label_path) as mask:
    if image.size != mask.size:
      raise ValueError(f'{stem}: image and annotation dimensions differ')
    w, h = image.size
    src_image = np.array(image.convert('RGB'))
    src_rgb = src_image[h // 2 :]
    img = cv2.resize(src_rgb, (512, 256), interpolation=cv2.INTER_LINEAR)
    if mask.mode == 'L':
      sm = nearest(np.asarray(mask)[h // 2 :], (256, 128))
      ids = np.where(sm < len(PALETTE), sm, 255).astype(np.uint8)
    else:
      sm = nearest(np.asarray(mask.convert('RGB'))[h // 2 :], (256, 128)).astype(np.int32)
      code = (sm[:, :, 0] << 16) + (sm[:, :, 1] << 8) + sm[:, :, 2]
      ids = np.full(code.shape, 255, np.uint8)
      for i, (r, g, b) in enumerate(PALETTE):
        ids[code == ((r << 16) + (g << 8) + b)] = i
  target = LUT[ids]
  curator = curb_dir / s / (stem + '.png')
  if curator.exists():
    with Image.open(curator) as verified:
      if verified.mode != 'L' or verified.size != (w, h):
        raise ValueError(f'{stem}: require native-resolution single-channel curb annotation')
      native = np.asarray(verified)
      if np.any(native > 1):
        raise ValueError(f'{stem}: curb annotation must use only zeros and ones')
      approved = nearest(native[h // 2 :], (256, 128)) == 1
      target[approved] = 4
  # Scene-level pre-screen independent of labels and weights. It does not establish physical route identity.
  gray = cv2.cvtColor(cv2.resize(src_image, (32, 32), interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2GRAY)
  dct = cv2.dct(gray.astype(np.float32))[:8, :8].reshape(-1)
  phash = int.from_bytes(np.packbits(dct[1:] > np.median(dct[1:])).tobytes(), 'big')
  path = out / (s + '-' + stem + '.npz')
  np.savez(path, image=img, target=target, source_ids=ids)
  return {
    'source_split': s,
    'stem': stem,
    'data': path.name,
    'group': 'block-' + str(int(stem) // 50) if stem.isdigit() else stem.rpartition('_')[0],
    'phash': format(phash, '016x'),
    'pixel_counts': np.bincount(target.ravel(), minlength=256)[:7].tolist(),
    'image_sha256': hashlib.sha256(rgb_path.read_bytes()).hexdigest(),
    'curb_annotated': curator.is_file(),
  }


def rank(v):
  return hashlib.sha256(('paint-calibration-v1/' + str(v)).encode()).hexdigest()


def near(a, b):
  return a['group'] == b['group'] or a['image_sha256'] == b['image_sha256'] or (int(a['phash'], 16) ^ int(b['phash'], 16)).bit_count() <= 6


def main():
  p = argparse.ArgumentParser(description=__doc__)
  p.add_argument('native', type=Path, help='cache with official source manifests, selection.json, train/{rgb,mask} and val/rgb')
  p.add_argument('val_masks', type=Path)
  p.add_argument('curbs', type=Path)
  p.add_argument('output', type=Path)
  p.add_argument('--frozen-split', type=Path, help='Rebuild labels while retaining the prior image/role assignments and source image SHA')
  args = p.parse_args()
  cv2.setNumThreads(1)
  args.output.mkdir(exist_ok=True, parents=True)
  selected = json.loads((args.native / 'selection.json').read_text())
  jobs = []
  if set(selected['train']) & set(selected['val']):
    raise ValueError('train and validation stems overlap')
  for s in ('train', 'val'):
    names = json.loads((args.native / (s + '-rgb.json')).read_text())
    for stem in selected[s]:
      folder = args.val_masks if s == 'val' else args.native / s / 'mask'
      jobs.append((s, stem, args.native / s / 'rgb' / names[stem][1], folder / (stem + '.png'), args.curbs, args.output))
  with ThreadPoolExecutor(max_workers=4) as pool:
    rows = list(pool.map(prepare_one, jobs))
  val = [r for r in rows if r['source_split'] == 'val']
  candidates = [r for r in rows if r['source_split'] == 'train' and not any(near(r, v) for v in val)]
  # Reserve whole numeric source blocks and visually-near scenes for calibration.
  # Keep manually collected positive curb training labels in the supervised set, subject to the validation guard.
  groups = sorted({r['group'] for r in candidates}, key=rank)
  curated_groups = {r['group'] for r in candidates if r['curb_annotated']}
  cal_groups = {g for g in groups if g not in curated_groups}
  cal_groups = set(sorted(cal_groups, key=rank)[: max(1, len(groups) // 15)])
  cal = [r for r in candidates if r['group'] in cal_groups]
  train = [r for r in candidates if not any(near(r, c) for c in cal)]
  if args.frozen_split:
    prior = json.loads(args.frozen_split.read_text())
    by_file = {r['data']: r for r in rows}

    def locked(role):
      updated = []
      for prev in prior[role]:
        current = by_file[prev['data']]
        if current['image_sha256'] != prev['image_sha256'] or current['source_split'] != prev['source_split']:
          raise ValueError('source of frozen split changed: ' + prev['data'])
        if role != 'train' and current['pixel_counts'] != prev['pixel_counts']:
          raise ValueError('held-out labels changed: ' + prev['data'])
        updated.append(current)
      return updated

    train, cal, val = (locked(role) for role in ('train', 'calibration', 'validation'))
  retained = {r['data'] for r in train + cal + val}
  rejected = [r['data'] for r in rows if r['data'] not in retained]
  manifest = {
    'labels': LABELS,
    'grid': [256, 128],
    'input_size': [512, 256],
    'source_roi': [0, 0.5, 1, 1],
    'split_method': 'RLMD original splits, exclude 50-ID blocks, identical SHA or DCT distance <=6 across splits. Route/location metadata unavailable.',
    'source': 'https://github.com/stu9113611/RLMD',
    'train': train,
    'calibration': cal,
    'validation': val,
    'excluded_for_split_separation': rejected,
  }
  (args.output / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
  for k in ('train', 'calibration', 'validation'):
    rows = manifest[k]
    print(k, len(rows), np.sum([r['pixel_counts'] for r in rows], axis=0).tolist(), flush=True)


if __name__ == '__main__':
  main()
