"""Bake both MQ4 models into the cockpit's packed display format.

Use the 2k GLB download linked in assets/showroom/CREDITS.md. Only needed
to re-export the asset, not to build or run the cockpit. The named parts
and component indices below refer to this particular Sketchfab export.
"""

import argparse
import hashlib
import json
import struct
from pathlib import Path

from sorento_rims import replace_rims

import fast_simplification
import numpy as np
from scipy.spatial import cKDTree
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

SHA256 = '165151035ce2ddec4159f52276770a955ab1531eada0e1d041c8dc2ba71582f3'
BODY, DARK, GLASS, SILVER, TAIL, LIGHT, TIRE, ALLOY = range(8)


def read_glb(raw):
  if hashlib.sha256(raw).hexdigest() != SHA256:
    raise ValueError('Unexpected source. Use the 2k Sorento GLB by twr422, see CREDITS.md')
  length = struct.unpack_from('<I', raw, 12)[0]
  g = json.loads(raw[20 : 20 + length])

  def attr(i):
    a = g['accessors'][i]
    b = g['bufferViews'][a['bufferView']]
    typ = np.dtype({5126: '<f4', 5125: '<u4', 5123: '<u2', 5121: '<u1'}[a['componentType']])
    k = {'VEC3': 3, 'SCALAR': 1}[a['type']]
    offset = 28 + length + b.get('byteOffset', 0) + a.get('byteOffset', 0)
    return np.ndarray((a['count'], k), typ, raw, offset, (b.get('byteStride', typ.itemsize * k), typ.itemsize))

  parts = {}

  def visit(i, t):
    node = g['nodes'][i]
    if 'matrix' in node:
      t = t @ np.array(node['matrix']).reshape(4, 4).T
    for child in node.get('children', []):
      visit(child, t)
    if 'mesh' in node:
      key = node['mesh']
      m = g['meshes'][key]['primitives'][0]
      v = attr(m['attributes']['POSITION']) @ t[:3, :3].T + t[:3, 3]
      normals = attr(m['attributes']['NORMAL']) @ np.linalg.inv(t[:3, :3])
      normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-8)
      parts[key] = v, normals, attr(m['indices']).reshape(-1, 3)

  visit(g['scenes'][0]['nodes'][0], np.eye(4))
  return parts


def islands(v, f):
  # Weld UV seams before identifying disconnected parts in the same material.
  _, idx = np.unique(v.round(5), axis=0, return_inverse=True)
  t = idx[f]
  a, b = t[:, 0], t[:, 1]
  size = idx.max() + 1
  mat = coo_matrix((np.ones(2 * len(t)), (np.r_[a, b], np.r_[b, t[:, 2]])), shape=(size, size))
  comp = connected_components(mat, directed=False)[1][a]
  return [f[comp == c] for c in np.argsort(-np.bincount(comp), kind='stable') if np.any(comp == c)]


def simplify(v, n, f, target):
  # Simplify each part separately, then transfer smooth original normals.
  indices, remap = np.unique(f.ravel(), return_inverse=True)
  points = v[indices]
  normals = n[indices]
  if len(f) <= target:
    return v[f], n[f]
  _, first, weld = np.unique(points.round(6), axis=0, return_index=True, return_inverse=True)
  faces = weld[remap].reshape(-1, 3)
  p, tri = fast_simplification.simplify(points[first], faces.astype(np.int32), target_count=target, agg=7)
  pts = p[tri]
  if not len(tri):
    return pts, pts
  face = np.cross(pts[:, 1] - pts[:, 0], pts[:, 2] - pts[:, 0])
  face /= np.maximum(np.linalg.norm(face, axis=1, keepdims=True), 1e-10)
  dist, near = cKDTree(points).query(p, k=6)
  candidate = normals[near[tri]]
  dots = (candidate * face[:, None, None, :]).sum(-1)
  weight = np.maximum(dots, 0.01) ** 4 / (dist[tri] + 0.0002) ** 2
  result = (candidate * weight[:, :, :, None]).sum(2)
  result /= np.maximum(np.linalg.norm(result, axis=2, keepdims=True), 1e-10)
  return pts, result


def add_inserts(bones):
  # Close the unmodelled engine compartment and door backs when articulated.
  def block(center, size, slot, bone=0):
    for axis in range(3):
      for direction in [-1, 1]:
        normal = [0, 0, 0]
        normal[axis] = direction
        for a, b in [(-1, -1), (1, -1), (1, 1), (-1, -1), (1, 1), (-1, 1)]:
          xyz = [direction, a, b]
          xyz = xyz[-axis:] + xyz[:-axis]
          pos = [round((c + s * t / 2) * 10000) for c, s, t in zip(center, size, xyz, strict=True)]
          bones[bone].extend(struct.pack('<hhhbbbB', *pos, *(127 * d for d in normal), slot))

  block((1.53, 0, 0.612), (1.12, 1.43, 0.264), DARK)
  block((2.147, 0, 0.46), (0.034, 1.34, 0.297), DARK)
  block((1.566, 0, 0.794), (0.601, 0.778, 0.112), GLASS)
  for y in [-0.68, 0.68]:
    block((1.57, y, 0.786), (0.9, 0.181, 0.12), DARK)
  for i in range(5):
    block((1.407 + i * 0.072, 0, 0.856), (0.024, 0.514, 0.012), DARK)
  for side in [-1, 1]:
    for x, joint, width in [(0.389, 1 if side == 1 else 2, 0.91), (-0.637, 3 if side == 1 else 4, 0.81)]:
      block((x, side * 0.838, 0.713), (width, 0.061, 0.589), DARK, joint)
      block((x, side * 0.781, 0.711), (width * 0.74, 0.119, 0.071), GLASS, joint)
      block((x + 0.085, side * 0.797, 0.921), (0.176, 0.036, 0.028), ALLOY, joint)
    block((-1.49, side * 0.843, 1.009), (0.226, 0.047, 0.144), DARK)
    block((-1.49, side * 0.873, 1.009), (0.084, 0.014, 0.084), GLASS)


def bake(parts, cabin_only=False):
  bones = [bytearray() for _ in range(8)]

  def add(key, slot, count, joint=0, components=None, wheel=None):
    v, n, f = parts[key]
    if components is not None:
      groups = islands(v, f)
      f = np.concatenate([groups[j] for j in components])
    target = count * 3 if slot == BODY else int(count * 1.5)
    if key == 380 and joint == 5:
      target = len(f)
    if key in (217, 385, 190, 31, 216, 219, 352, 70, 359, 382, 356, 230, 253, 313, 312, 206, 195, 185, 411, 419, 430, 447):
      target = len(f)
    p, norm = simplify(v, n, f, target)

    if wheel is not None:
      tyre, front, side = wheel
      t = parts[tyre][0]
      pivot = (t.max(0) + t.min(0)) / 2
      scale = np.array([0.235, 0.7411, 0.7411]) / np.ptp(t, axis=0)
      p = (p - pivot) * scale + [-side * (0.823 if front else 0.828), 0.37055, -1.4825 if front else 1.3325]
    else:
      # Fit the app's common Sorento envelope, with mirrors outside body width.
      scale = np.array([1.0363, 1.7 / 1.65970713, 4.815 / 4.6479])
      p = (p + [0, 0.08534301, -0.04004]) * scale
    p = p[:, :, [2, 0, 1]] * [-1, -1, 1]
    norm = (norm / scale)[:, :, [2, 0, 1]] * [-1, -1, 1]
    norm /= np.maximum(np.linalg.norm(norm, axis=2, keepdims=True), 1e-10)
    xyz = np.round(p * 10000).astype('<i2')
    keep = np.any(np.cross((xyz[:, 1] - xyz[:, 0]).astype(int), (xyz[:, 2] - xyz[:, 0]).astype(int)), axis=1)
    data = np.empty(xyz.shape[:2], dtype=[('p', '<i2', 3), ('n', 'i1', 3), ('m', 'u1')])
    data['p'], data['n'], data['m'] = xyz, np.round(norm * 127), slot
    if key == 352:
      # Inner pair of vertical lenses moves with the liftgate.
      data['m'][p[:, :, 2].mean(1) < 0.91] = LIGHT
    bones[joint].extend(data[keep].tobytes())

  # Shared MQ4 cabin. The SketchUp exterior has no seats or dashboard.
  # Reuse only the internal surfaces from the attributed PHEV download.
  add(55, DARK, 885)
  add(57, GLASS, 165)
  add(176, DARK, 240)
  add(143, DARK, 136)
  add(395, DARK, 115)
  add(25, DARK, 116)
  add(27, DARK, 150)
  for joint, trim in [(1, 342), (2, 306), (3, 277), (4, 231)]:
    add(trim, DARK, 204, joint)
  if cabin_only:
    return bones
  # Main stampings, rocker panels, arch trim, rails, roof and glass.
  add(380, BODY, 4950, components=[0, 1, 2, 3, 7, 8, 9, 10, 11])
  add(380, BODY, 330, 5, [5])
  add(380, BODY, 650, 6, [4, 6])
  add(87, BODY, 1075)
  add(378, BODY, 430)
  add(29, BODY, 168)
  add(31, BODY, 195)
  add(190, GLASS, 355, components=[0, 2, 3])
  add(391, SILVER, 496)
  add(381, GLASS, 410)
  add(382, DARK, 830)
  add(384, DARK, 102)
  add(387, DARK, 228, components=[0, 1, 2])
  add(390, DARK, 154)
  add(394, DARK, 66)
  add(185, BODY, 60)
  add(195, BODY, 102, 7)
  add(82, DARK, 90)
  add(84, SILVER, 32)
  # Nose and front lighting.
  add(191, DARK, 2600)
  add(375, DARK, 110)
  add(371, SILVER, 475)
  add(372, ALLOY, 104)
  add(374, DARK, 315)
  add(385, SILVER, 32)
  add(386, DARK, 36)
  add(392, DARK, 88)
  add(63, LIGHT, 1410)
  add(65, GLASS, 1500)
  add(64, ALLOY, 320, components=[0, 1])
  add(67, ALLOY, 150)
  add(192, SILVER, 174)
  add(193, DARK, 92)
  # Liftgate, taillights and lower valance.
  for k, m, b in [
    (206, BODY, 1070),
    (207, SILVER, 104),
    (212, DARK, 194),
    (214, DARK, 220),
    (216, GLASS, 72),
    (217, SILVER, 38),
    (219, TAIL, 60),
    (221, SILVER, 90),
    (397, ALLOY, 50),
  ]:
    add(k, m, b, 6)
  add(352, TAIL, 340, 0, [0, 1])
  add(352, TAIL, 175, 6, [2, 3])
  add(353, DARK, 214, components=[0, 1])
  add(356, BODY, 365)
  add(358, SILVER, 276)
  add(359, DARK, 428)
  add(362, GLASS, 146)
  add(367, TAIL, 60)

  # Order follows parked_parts.js. Source -X is vehicle left.
  for joint, ids in [
    (1, [313, 338, 316, 320, 349, 318, 322, 348, 347, 399]),
    (2, [312, 302, 283, 311, 286, 280, 304, 287, 290, 400]),
  ]:
    for k, (m, b) in zip(
      ids,
      [
        (BODY, 355),
        (BODY, 198),
        (BODY, 64),
        (GLASS, 107),
        (GLASS, 110),
        (SILVER, 180),
        (DARK, 122),
        (DARK, 143),
        (LIGHT, 46),
        (DARK, 84),
      ],
      strict=True,
    ):
      add(k, m, b, joint)
  for joint, ids in [(3, [253, 258, 254, 259, 256, 262, 257, 252]), (4, [230, 248, 226, 229, 228, 224, 225, 245])]:
    for k, (m, b) in zip(
      ids,
      [(BODY, 306), (BODY, 273), (BODY, 68), (GLASS, 55), (GLASS, 134), (SILVER, 97), (DARK, 76), (DARK, 67)],
      strict=True,
    ):
      add(k, m, b, joint)
  # Recentre each wheel independently. The source has a slight steering angle.
  for tyre, rim, spokes, front, side in [
    (411, 404, 408, True, 1),
    (447, 440, 444, True, -1),
    (419, 426, 422, False, 1),
    (430, 437, 433, False, -1),
  ]:
    for k, m, b in [(tyre, TIRE, 420), (rim, ALLOY, 422), (spokes, SILVER, 234)]:
      add(k, m, b, wheel=(tyre, front, side))
  add_inserts(bones)
  return b''.join(bones), [len(b) // 30 for b in bones]


def read_dae(raw):
  import xml.etree.ElementTree as ET

  if hashlib.sha256(raw).hexdigest() != '47db4955a774d68394a1fc6437d467928b5f80eab9974002469031e6d2fad5fb':
    raise ValueError('Unexpected SketchUp COLLADA export')
  doc = ET.fromstring(raw.replace(b' xmlns="http://www.collada.org/2005/11/COLLADASchema"', b''))
  nodes = {'#' + e.get('id'): e for e in doc.iter() if e.get('id')}
  pieces = {}

  def visit(node, t):
    if node.find('matrix') is not None:
      t = t @ np.fromstring(node.findtext('matrix'), sep=' ').reshape(4, 4)
    for child in node.findall('node'):
      visit(child, t)
    for sub in node.findall('instance_node'):
      visit(nodes[sub.get('url')], t)
    for ref in node.findall('instance_geometry'):
      mats = {m.get('symbol'): int(m.get('target')[3:]) for m in ref.iter('instance_material')}
      geom = nodes[ref.get('url')]
      for tri in geom.iter('triangles'):
        material = mats[tri.get('material')]
        data = {}
        for attr in geom.find('mesh/vertices'):
          data[attr.get('semantic')] = np.fromstring(nodes[attr.get('source')].findtext('float_array'), sep=' ').reshape(
            -1, 3
          )
        v = (data['POSITION'] @ t[:3, :3].T + t[:3, 3]) * 0.0254
        n = data['NORMAL'] @ np.linalg.inv(t[:3, :3])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-10)
        f = (
          np.fromstring(tri.findtext('p'), dtype=np.int32, sep=' ')
          .reshape(-1, len(tri.findall('input')))[:, 0]
          .reshape(-1, 3)
        )
        key = (material, node.get('name').replace('_2021_Kia_Sorento_', ''))
        pieces.setdefault(key, []).append((v, n, f))

  visit(doc.find('.//visual_scene'), np.eye(4))
  return pieces


def bake_pe(pieces, bones):
  from collections import defaultdict

  by = defaultdict(list)
  for (m, _), seq in pieces.items():
    by[m].extend(seq)

  # SketchUp has both reversed back faces and separate front / back materials.
  # Deduplicate by position within a part and place all visible trim on its door.
  attach = {
    9: [[76, 81, 88], [77, 82, 85], [75, 86], [74, 87], [27], [73, 79, 93], [89]],
    3290: [[2], [5], [3], [4], [], [1]],
    6255: [[1, 15, 17, 24], [2, 16, 18, 25], [3, 19, 21, 23], [4, 5, 20, 22]],
    3397: [[16, 23, 27], [11, 15, 22], [6, 19], [3, 25], [], [14, 18, 21, 31, 35]],
    3419: [[6], [7], [10], [9], [], [1, 11]],
    5466: [[1], [3]],
    3534: [[16], [17], [], [], [], [22]],
    5946: [[], [], [], [], [], [2]],
    6084: [[5, 10, 11], [6, 13, 14], [], [], [], [8, 20]],
    2835: [[6], [7], [], [], [], [0, 1, 2, 3, 4, 5, 8, 9]],
    21: [[], [], [], [], [], [233]],
  }
  materials = {
    9: BODY,
    21: DARK,
    875: DARK,
    1081: ALLOY,
    1459: LIGHT,
    1569: GLASS,
    2835: SILVER,
    3290: GLASS,
    3397: DARK,
    3408: DARK,
    3419: DARK,
    3534: ALLOY,
    4090: SILVER,
    4978: DARK,
    5466: LIGHT,
    5485: TIRE,
    5530: ALLOY,
    5946: TAIL,
    6084: DARK,
    6255: SILVER,
    6465: DARK,
  }
  for m, slot in materials.items():
    for i, (v, n, f) in enumerate(by[m]):
      if (
        m == 21
        and i in (104, 105, 115, 122, 128, 134, 222, 223, 229, 230, 234, 235, 236, 237, 238, 239)
        or m == 9
        and i in (16, 17, 22, 35, 36, 39)
        or m == 875
        and i == 0
        or m == 3397
        and i in (0, 46)
        or m == 4090
        and i < 14
        or m == 5485
        and i % 2
      ):
        continue
      joint = next((k for k, ids in enumerate(attach.get(m, []), 1) if i in ids), 0)
      mat = slot
      if m == 21 and i in (160, 233):
        mat = SILVER
      if m == 3419 and i == 8:
        mat = BODY
      if m == 3290 and i in (6, 7, 10):
        mat = BODY
      if m == 3397 and i in (1, 4, 13):
        mat = BODY
      if m == 1569 and i >= 10:
        mat = LIGHT
      if m == 2835 and i in (6, 7):
        mat = GLASS
      if m == 3534 and i < 14:
        mat = DARK
      _, ind = np.unique(v.round(6), axis=0, return_inverse=True)
      _, unique = np.unique(np.sort(ind[f], axis=1), axis=0, return_index=True)
      f = f[np.sort(unique)]
      factor = {
        9: 1,
        21: 0.27,
        6255: 0.125,
        6084: 0.06,
        2835: 0.12,
        4978: 0.1,
        5485: 1,
        5530: 0.24,
        5946: 0.47,
        3397: 0.35,
        4090: 0.29,
      }.get(m, 0.65)
      limit = max(20, int(len(f) * factor))
      p, norm = simplify(v, n, f, limit)
      if not len(p):
        continue
      if m in (5485, 5530, 3408) or (m == 3290 and i >= 13):
        front, side = v[:, 1].mean() < 2, 1 if v[:, 0].mean() > 0.5 else -1
        t = by[5485][(0 if front else 6) if side == 1 else (2 if front else 4)][0]
        center = (t.max(0) + t.min(0)) / 2
        scale = np.array([0.235, 0.7411, 0.7411]) / np.ptp(t, axis=0)
        p = (p - center) * scale + [side * (0.823 if front else 0.828), -1.4825 if front else 1.3325, 0.37055]
      else:
        scale = np.array([0.98429, 0.984878, 0.970456])
        p = (p - [0.51067, 2.28710, 0]) * scale
      p = p[:, :, [1, 0, 2]] * [-1, 1, 1]
      norm = (norm / scale)[:, :, [1, 0, 2]] * [-1, 1, 1]
      norm /= np.maximum(np.linalg.norm(norm, axis=2, keepdims=True), 1e-10)
      xyz = np.round(p * 10000).astype('<i2')
      keep = np.any(np.cross((xyz[:, 1] - xyz[:, 0]).astype(int), (xyz[:, 2] - xyz[:, 0]).astype(int)), axis=1)
      data = np.empty(xyz.shape[:2], dtype=[('p', '<i2', 3), ('n', 'i1', 3), ('m', 'u1')])
      data['p'], data['n'], data['m'] = xyz, np.round(norm * 127), mat
      if m == 5946 and i in (0, 3):
        data['m'][p[:, :, 2].mean(1) < 0.914] = LIGHT
        inner = np.abs(p[:, :, 1].mean(1)) < 0.713
        bones[6].extend(data[keep & inner].tobytes())
        keep &= ~inner
      bones[joint].extend(data[keep].tobytes())
  add_inserts(bones)
  bones[0] = replace_rims(bones[0])
  return b''.join(bones), [len(b) // 30 for b in bones]


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('model_2025', type=Path, help='SketchUp COLLADA export, even if named .zip')
  parser.add_argument('model_2022', type=Path, help='Sketchfab 2k GLB by twr422')
  args = parser.parse_args()
  web = Path(__file__).resolve().parents[2] / 'openpilot/selfdrive/carrot/web'
  phev = read_glb(args.model_2022.read_bytes())
  results = {
    'sorento': bake_pe(read_dae(args.model_2025.read_bytes()), bake(phev, cabin_only=True)),
    'sorento2022': bake(phev),
  }
  manifest = {}
  for name, (data, counts) in results.items():
    if len(counts) != 8 or min(counts) <= 0 or len(data) != sum(counts) * 30 or len(data) > 3900000:
      raise ValueError(f'Invalid mesh or articulation ranges for {name}')
    manifest[name] = {'triangles': counts, 'sha256': hashlib.sha256(data).hexdigest()}
  for name, (data, _) in results.items():
    (web / 'assets/showroom' / f'{name}.bin').write_bytes(data)
  (web / 'src/features/cockpit/sorento_parts.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf8')
