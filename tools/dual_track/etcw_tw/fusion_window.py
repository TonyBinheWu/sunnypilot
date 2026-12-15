"""Export one verified Dual window for private, local Fusion TW v2 replay."""
import argparse
from pathlib import Path

import numpy as np

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp
from openpilot.sunnypilot.modeld_v2.tw_view import dual_view
from . import scenes
from .fusion_tw_v2 import desktop, IMAGE


def window(folder, first):
  desktop()
  scenes.verify(folder)
  path = folder / 'rlog.zst'
  rows = scenes.selected_pairs(scenes.pairs(scenes.events(path), with_timing=True), first)
  horizon = scenes.vehicle_long_time(scenes.events(path))
  road, wide = folder / 'fcamera.hevc', folder / 'ecamera.hevc'
  size = scenes.dimensions(road)
  if scenes.dimensions(wide) != size or len(rows) != 172:
    raise ValueError('incompatible camera sequence')
  result = np.empty((len(rows), *IMAGE), np.uint8)
  previous = None
  with scenes.stream(road, size, rows[0][0], len(rows)) as read_a, scenes.stream(wide, size, rows[0][1], len(rows)) as read_b:
    for i, row in enumerate(rows):
      if i == 0 or previous != row[2]:
        previous = row[2]
        warp = CameraWarp(size, previous, expanded=False, periphery=dual_view)
      result[i] = warp(read_a(), read_b())
  return result, horizon


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('segment', type=Path)
  parser.add_argument('first', type=int, help='first scored frame index in fcamera.hevc')
  parser.add_argument('output', type=Path)
  args = parser.parse_args()
  frames, horizon = window(args.segment, args.first)
  with args.output.open('xb') as f:
    np.save(f, frames, allow_pickle=False)
  print(f'--horizon {horizon:.9g}')


if __name__ == '__main__':
  main()
