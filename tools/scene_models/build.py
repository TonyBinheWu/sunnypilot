#!/usr/bin/env python3
"""Packs the project's vehicle, person and own-car meshes for the 3D view of the C3X and the C4.

Usage: python tools/scene_models/build.py
Reads carrot/web/assets/road-models-v1.glb and the cluster's OBJ files, writes assets/vehicle_models/scene_models.npz.
Vertices are x right, y up, z forward in metres, standing on the ground around their middle. A vertex alpha of 0 marks paint.
"""
import json
from pathlib import Path
import struct

import numpy as np

SELFDRIVE = Path(__file__).resolve().parents[2] / 'openpilot/selfdrive'
GLB = SELFDRIVE / 'carrot/web/assets/road-models-v1.glb'
CARS = SELFDRIVE / 'carrot/cluster/assets/models'
OUTPUT = SELFDRIVE / 'assets/vehicle_models/scene_models.npz'
KINDS = ('sedan', 'suv', 'mpv', 'pickup', 'truck', 'bus', 'motorcycle', 'bicycle', 'person')
# The cluster's own-car files are one unit wide, long and high: name, file, width with mirrors, height, length
OWN = (('ev6', 'ev6/ev6_cluster.obj', 2.08, 1.55, 4.68), ('ioniq5', 'others/ioniq5_cluster.obj', 2.08, 1.60, 4.64),
       ('sportage', 'others/sportage_cluster.obj', 2.04, 1.65, 4.66), ('carnival', 'others/carnival_cluster.obj', 2.18, 1.78, 5.16))
PAINT = (255, 255, 255, 0)
MATERIALS = {'body': PAINT, 'Material': (120, 124, 128, 255), 'Material.002': (26, 29, 33, 255), 'Material.003': (16, 17, 19, 255),
             'light': (215, 232, 250, 255), 'stop_light': (200, 34, 30, 255), 'wheel': (18, 19, 21, 255), 'riting': (225, 140, 40, 255)}
OTHER = (52, 55, 59, 255)
PAINTED = 'rgb_808892'  # the body in the files that name their materials by color


def finish(material):
  if material == PAINTED:
    return PAINT
  if material.startswith('rgb_'):
    return (*bytes.fromhex(material[4:]), 255)
  return MATERIALS.get(material, OTHER)


def is_lamp(material):
  red, green, _, solid = finish(material)
  return bool(solid) and red > 150 and green < 60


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


def own_car(path, width, height, length):
  points, faces, materials, material = [], [], [], ''
  for line in path.read_text(encoding='utf-8', errors='ignore').splitlines():
    part = line.split()
    if not part:
      continue
    if part[0] == 'v':
      points.append([float(v) for v in part[1:4]])
    elif part[0] == 'usemtl':
      material = part[1]
    elif part[0] == 'f':
      corner = [int(p.split('/')[0]) - 1 for p in part[1:]]
      for a, b in zip(corner[1:], corner[2:], strict=False):
        faces.append((corner[0], a, b))
        materials.append(material)
  points, faces = np.array(points), np.array(faces)
  low, high = points.min(0), points.max(0)
  points = (points - [(low[0] + high[0]) / 2, (low[1] + high[1]) / 2, low[2]]) / (high - low)
  points = np.c_[points[:, 0] * width, points[:, 2] * height, points[:, 1] * length]
  lamps = points[faces[[is_lamp(m) for m in materials]]]
  if len(lamps) and lamps[..., 2].mean() > 0:
    points *= [-1., 1., -1.]
  corners = points[faces]
  flat = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
  smooth = np.zeros_like(points)
  for k in range(3):
    np.add.at(smooth, faces[:, k], flat)
  smooth /= np.maximum(np.linalg.norm(smooth, axis=1, keepdims=True), 1e-9)
  if (smooth * (points - points.mean(0))).sum(1).mean() < 0:
    smooth = -smooth
  color = np.repeat(np.array([finish(m) for m in materials]), 3, axis=0)
  rows, index = np.unique(np.c_[faces.reshape(-1), color], axis=0, return_inverse=True)
  return points[rows[:, 0]], smooth[rows[:, 0]], rows[:, 1:], index.reshape(-1)


def main():
  arrays = {}
  models = list(road_models()) + [(f'own_{name}', *own_car(CARS / file, *size)) for name, file, *size in OWN]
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
