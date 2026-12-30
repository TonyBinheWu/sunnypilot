#!/usr/bin/env python3
"""Packs the project's vehicle and person meshes for the 3D view of the C3X and the C4.

Usage: python tools/scene_models/build.py
Our own car comes from build_own.py.
Reads carrot/web/assets/road-models-v1.glb, writes assets/vehicle_models/scene_models.npz.
Vertices are x right, y up, z forward in metres, standing on the ground around their middle.
"""
import json
from pathlib import Path
import struct

import numpy as np

SELFDRIVE = Path(__file__).resolve().parents[2] / 'openpilot/selfdrive'
GLB = SELFDRIVE / 'carrot/web/assets/road-models-v1.glb'
OUTPUT = SELFDRIVE / 'assets/vehicle_models/scene_models.npz'
KINDS = ('sedan', 'suv', 'mpv', 'pickup', 'truck', 'bus', 'motorcycle', 'bicycle', 'person')


def road_models():
  data = GLB.read_bytes()
  size = struct.unpack('<I', data[12:16])[0]
  meta, body = json.loads(data[20:20 + size]), data[28 + size:]

  def read(index):
    a = meta['accessors'][index]
    view = meta['bufferViews'][a['bufferView']]
    kind = np.dtype({5126: '<f4', 5121: 'u1', 5123: '<u2', 5125: '<u4'}[a['componentType']])
    width = {'SCALAR': 1, 'VEC3': 3, 'VEC4': 4}[a['type']]
    start = view.get('byteOffset', 0) + a.get('byteOffset', 0)
    return np.ndarray((a['count'], width), kind, body, start, (view.get('byteStride') or kind.itemsize * width, kind.itemsize)).copy()

  for node in meta['nodes']:
    name = node.get('name') or ''
    if 'mesh' not in node or name.rsplit('_', 1)[0] not in KINDS:
      continue
    part = meta['meshes'][node['mesh']]['primitives'][0]
    where, normal, color = (read(part['attributes'][key]) for key in ('POSITION', 'NORMAL', 'COLOR_0'))
    mirror = np.array([-1., 1., 1.])  # glTF: -x is right
    yield name, where * mirror, normal * mirror, np.c_[color[:, :3], np.full(len(color), 255)], read(part['indices'])[:, 0]


def main():
  arrays = {}
  models = list(road_models())
  for name, where, normal, color, index in models:
    assert len(where) < 65536, name
    unit = float(np.abs(where).max()) / 32767
    arrays[name + '/unit'] = np.float32(unit)
    arrays[name + '/where'] = np.round(where / unit).astype(np.int16)
    arrays[name + '/normal'] = np.round(np.clip(normal, -1, 1) * 127).astype(np.int8)
    arrays[name + '/color'] = color.astype(np.uint8)
    arrays[name + '/index'] = index.astype(np.uint16)
  np.savez_compressed(OUTPUT, **arrays)
  print(OUTPUT.name, OUTPUT.stat().st_size, len(models), 'models')


if __name__ == '__main__':
  main()
