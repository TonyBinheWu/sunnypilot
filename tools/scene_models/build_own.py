#!/usr/bin/env python3
"""Packs the showroom cars of the cockpit as our own car in the 3D view of the C3X and the C4.

Usage: python tools/scene_models/build_own.py [id ...]   (needs a display and raylib, both only for this tool)
Reads carrot/web/assets/showroom/*.bin, writes assets/vehicle_models/own/*.npz. Credits: carrot/web/assets/showroom/CREDITS.md.
What cannot be seen from outside is left out, and a mesh with too many triangles is simplified where its shape allows it.
Vertices are x right, y up, z forward in metres, standing on the ground around their middle. The alpha tells what a vertex is, see the codes.
"""
import json
from math import cos, pi, sin, sqrt
from pathlib import Path
import sys

import numpy as np
import pyray as rl

SELFDRIVE = Path(__file__).resolve().parents[2] / 'openpilot/selfdrive'
SOURCE = SELFDRIVE / 'carrot/web/assets/showroom'
OUTPUT = SELFDRIVE / 'assets/vehicle_models/own'
VERTEX = np.dtype([('at', '<i2', 3), ('normal', 'i1', 3), ('slot', 'u1')])
MOST = 30000  # triangles
VIEWS, PIXELS = 90, 1500
# Overall length in metres. The showroom keeps the proportions, some of its cars are a little small.
LENGTH = {'ev6': 4.68, 'ev9': 5.01, 'sorento': 4.815, 'sorento2022': 4.81, 'carnival': 5.155, 'sportage': 4.66, 'picanto': 3.595, 'stonic': 4.14,
          'k2500': 5.12, 'staria': 5.253, 'stariavan': 5.253, 'stariacamper': 5.253, 'palisade': 4.98, 'kona': 4.35, 'inster': 3.825, 'venue': 3.995,
          'santafe': 4.83, 'mufasa': 4.475, 'tucson': 4.67, 'tucsonpremium': 4.67, 'custin': 4.95, 'porter2': 5.12, 'ioniq5': 4.635, 'ioniq5n': 4.715,
          'qt500': 5.36}
# The codes in the alpha, the shader of onroad/scene_models.py knows them
PAINT, HEADLAMP, GLASS, METAL, TAIL, PLAIN = 0, 235, 240, 245, 250, 255


def finish(slot, x, y, z, facelift):
  """Color of a triangle around (forward, left, up), like the shader of the showroom without its reflections."""
  if facelift and abs(y) > .70 and slot != 6:  # the wheels
    radius = sqrt((x - (1.4825 if x > 0 else -1.3325)) ** 2 + (z - .37055) ** 2)
    if radius < .291:
      return (12, 13, 15, PLAIN) if radius > .279 else (196, 199, 204, METAL) if slot == 3 else (46, 49, 55, METAL) if slot == 7 else (22, 24, 28, PLAIN)
  if slot == 0:
    return 255, 255, 255, PAINT
  if slot == 2:
    return 12, 19, 28, GLASS
  if slot in (3, 7):
    return 150, 158, 172, METAL
  if slot == 4:
    return (200, 26, 28, TAIL) if z > .45 else (92, 10, 14, PLAIN)
  if slot == 5:
    return (205, 222, 240, HEADLAMP) if x > 0 else (120, 60, 60, TAIL)
  return (17, 18, 21, PLAIN) if slot == 6 else (30, 34, 40, PLAIN)


def seen(corners):
  """Which triangles can be seen from outside, by drawing every one in its own color."""
  count = len(corners)
  ident = np.arange(1, count + 1)
  color = np.repeat(np.c_[ident & 255, ident >> 8 & 255, ident >> 16, np.full(count, 255)], 3, axis=0).astype(np.uint8)
  mesh = rl.ffi.new('Mesh *')
  mesh.vertexCount, mesh.triangleCount = count * 3, count
  for name, data, kind in (('vertices', np.float32(corners.reshape(-1, 3)).tobytes(), 'float *'), ('colors', color.tobytes(), 'unsigned char *')):
    memory = rl.mem_alloc(len(data))
    rl.ffi.memmove(memory, data, len(data))
    setattr(mesh, name, rl.ffi.cast(kind, memory))
  rl.upload_mesh(mesh, False)
  material, target, found = rl.load_material_default(), rl.load_render_texture(PIXELS, PIXELS), np.zeros(count + 1, bool)
  middle = (corners.reshape(-1, 3).min(0) + corners.reshape(-1, 3).max(0)) / 2
  for i in range(VIEWS):
    up = 1. - 1.2 * (i + .5) / VIEWS  # from above down to a little below the horizon
    out, turn = sqrt(max(0., 1 - up * up)), pi * (1 + sqrt(5)) * i
    eye = middle + 12 * np.array([out * cos(turn), up, out * sin(turn)])
    camera = rl.Camera3D(rl.Vector3(*eye), rl.Vector3(*middle), rl.Vector3(0, 0, 1) if out < .2 else rl.Vector3(0, 1, 0), 5.9, rl.CameraProjection.CAMERA_ORTHOGRAPHIC)
    rl.begin_texture_mode(target)
    rl.clear_background(rl.Color(0, 0, 0, 255))
    rl.begin_mode_3d(camera)
    rl.rl_disable_backface_culling()
    rl.rl_disable_color_blend()
    rl.draw_mesh(mesh[0], material, rl.matrix_identity())
    rl.end_mode_3d()
    rl.end_texture_mode()
    rl.rl_enable_color_blend()
    rl.rl_enable_backface_culling()
    image = rl.load_image_from_texture(target.texture)
    pixel = np.frombuffer(rl.ffi.buffer(image.data, PIXELS * PIXELS * 4), np.uint8).reshape(-1, 4).astype(int)
    found[np.unique(pixel[:, 0] | pixel[:, 1] << 8 | pixel[:, 2] << 16)] = True
    rl.unload_image(image)
  rl.unload_render_texture(target)
  rl.unload_mesh(mesh[0])
  return found[1:]


def planes(at, faces):
  normal = np.cross(at[faces[:, 1]] - at[faces[:, 0]], at[faces[:, 2]] - at[faces[:, 0]])
  size = np.linalg.norm(normal, axis=1)
  return normal / np.maximum(size, 1e-12)[:, None], size


def simplify(corners, normals, colors, most):
  """Moves points onto neighbours where the shape changes least, until there are few enough triangles. Edges of materials and openings hold."""
  _, first, index = np.unique(np.round(corners.reshape(-1, 3) / .0008).astype(int), axis=0, return_index=True, return_inverse=True)
  at, faces = corners.reshape(-1, 3)[first], index.reshape(-1, 3)
  shade = np.unique(colors, axis=0, return_inverse=True)[1].reshape(-1)
  whole = (faces[:, 0] != faces[:, 1]) & (faces[:, 1] != faces[:, 2]) & (faces[:, 0] != faces[:, 2])
  faces, normals, colors, shade = faces[whole], normals[whole], colors[whole], shade[whole]

  def quadric(normal, point, weight):
    plane = np.c_[normal, -(normal * point).sum(1)]
    return np.einsum('ni,nj,n->nij', plane, plane, weight)

  total = np.zeros((len(at), 4, 4))
  normal, size = planes(at, faces)
  each = quadric(normal, at[faces[:, 0]], size)
  for k in range(3):
    np.add.at(total, faces[:, k], each)
  sides = np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]])
  owner = np.tile(np.arange(len(faces)), 3)
  _, pair, count = np.unique(np.sort(sides, axis=1), axis=0, return_inverse=True, return_counts=True)
  pair = pair.reshape(-1)
  low, high = np.full(len(count), 99), np.full(len(count), -1)
  np.minimum.at(low, pair, shade[owner])
  np.maximum.at(high, pair, shade[owner])
  hold = (count[pair] == 1) | (low[pair] != high[pair])
  a, b = at[sides[hold, 0]], at[sides[hold, 1]]
  wall = np.cross(b - a, normal[owner[hold]])
  length = np.linalg.norm(wall, axis=1)
  each = quadric(wall / np.maximum(length, 1e-12)[:, None], a, 6 * length ** 2)
  for k in range(2):
    np.add.at(total, sides[hold, k], each)

  for _ in range(400):
    if len(faces) <= most:
      break
    edges = np.unique(np.sort(np.concatenate([faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]]), axis=1), axis=0)
    both = total[edges[:, 0]] + total[edges[:, 1]]
    ends = np.concatenate([at[edges], np.ones((len(edges), 2, 1))], axis=2)
    cost = np.einsum('nki,nij,nkj->nk', ends, both, ends)
    long = np.linalg.norm(at[edges[:, 0]] - at[edges[:, 1]], axis=1)
    target = cost.argmin(1)
    order = np.argsort(cost.min(1) + 1e-9 * long)[:max(200, min(len(edges) // 5, (len(faces) - most) * 2))]
    # Every point takes part once per round, and so do its neighbours
    rank = np.full(len(at), len(order) + 1)
    np.minimum.at(rank, edges[order].reshape(-1), np.repeat(np.arange(len(order)), 2))
    near = rank.copy()
    for u, v in ((0, 1), (1, 2), (2, 0)):
      np.minimum.at(near, faces[:, u], rank[faces[:, v]])
      np.minimum.at(near, faces[:, v], rank[faces[:, u]])
    mine = np.arange(len(order))
    chosen = order[(near[edges[order, 0]] >= mine) & (near[edges[order, 1]] >= mine)][:max(1, (len(faces) - most + 1) // 2)]
    kept, gone = edges[chosen, target[chosen]], edges[chosen, 1 - target[chosen]]
    to = np.arange(len(at))
    to[gone] = kept
    moved = to[faces]
    alive = (moved[:, 0] != moved[:, 1]) & (moved[:, 1] != moved[:, 2]) & (moved[:, 0] != moved[:, 2])
    before, after = planes(at, faces)[0], planes(at, moved)[0]
    turned = alive & (moved != faces).any(1) & ((before * after).sum(1) < .3)
    if turned.any():  # that would fold the surface: not here
      bad = np.zeros(len(at), bool)
      bad[faces[turned].reshape(-1)] = True
      total[gone[bad[gone]]] *= 4
      kept, gone = kept[~bad[gone]], gone[~bad[gone]]
      to = np.arange(len(at))
      to[gone] = kept
      moved = to[faces]
      alive = (moved[:, 0] != moved[:, 1]) & (moved[:, 1] != moved[:, 2]) & (moved[:, 0] != moved[:, 2])
    total[kept] += total[gone]
    faces, normals, colors = moved[alive], normals[alive], colors[alive]
  return at[faces], normals, colors


def pack(corners, normals, colors):
  """Corners at the same place that look the same become one."""
  at, n, c = np.round(corners.reshape(-1, 3), 4), np.round(normals.reshape(-1, 3) * 24), np.repeat(colors, 3, axis=0)
  _, first, index = np.unique(np.c_[at, n, c], axis=0, return_index=True, return_inverse=True)
  return at[first], normals.reshape(-1, 3)[first], c[first], index.reshape(-1)


def convert(name):
  data = np.frombuffer((SOURCE / f'{name}.bin').read_bytes(), VERTEX)
  own = data['at'].reshape(-1, 3, 3) * 1e-4  # forward, left, up
  middle, slot = own.mean(1), data['slot'][::3]
  colors = np.array([finish(int(s), *p, name == 'sorento') for s, p in zip(slot, middle, strict=True)], np.uint8)
  low, high = own.reshape(-1, 3).min(0), own.reshape(-1, 3).max(0)
  scale = LENGTH[name] / (high[0] - low[0])
  own = (own - [(low[0] + high[0]) / 2, 0., low[2]]) * scale
  turned = [-1., 1., 1.]
  corners = own[..., [1, 2, 0]] * turned
  normals = data['normal'].reshape(-1, 3, 3)[..., [1, 2, 0]] / 127. * turned
  keep = seen(corners)
  corners, normals, colors = corners[keep], normals[keep], colors[keep]
  corners, normals, colors = simplify(corners, normals, colors, MOST)
  where, normal, color, index = pack(corners, normals, colors)
  assert len(where) < 65536, name
  unit = float(np.abs(where).max()) / 32767
  size = np.ptp(where, axis=0)
  low = where[(where[:, 1] > .3) & (where[:, 1] < .5 * size[1])]
  size[0] = np.ptp(low[:, 0])  # the body, without the mirrors
  np.savez_compressed(OUTPUT / f'{name}.npz', unit=np.float32(unit), where=np.round(where / unit).astype(np.int16),
                      normal=np.round(normal * 127).astype(np.int8), color=color, index=index.astype(np.uint16), size=np.float32(size))
  print(f'{name:14} {len(keep):7} -> {keep.sum():6} seen -> {len(index) // 3:6} triangles, {len(where):6} vertices,',
        f'{(OUTPUT / f"{name}.npz").stat().st_size // 1024} KiB,', size.round(2), flush=True)


def main():
  OUTPUT.mkdir(exist_ok=True)
  rl.set_trace_log_level(rl.TraceLogLevel.LOG_ERROR)
  rl.set_config_flags(rl.ConfigFlags.FLAG_WINDOW_HIDDEN)
  rl.init_window(64, 64, 'build')
  for name in sys.argv[1:] or json.loads((SOURCE / 'catalog.json').read_text(encoding='utf-8')):
    convert(name)
  rl.close_window()


if __name__ == '__main__':
  main()
