"""Bake the repository's attributed EV6 cluster mesh into the offline preview."""
from collections import defaultdict
from math import cos, pi, sin
from pathlib import Path
import struct

import numpy as np

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parents[3] / 'cluster/assets/models/ev6/ev6_cluster.obj'
PAINT, GLASS, TRIM, RUBBER, ALLOY, DARK_ALLOY, HEAD, FRONT_TURN, REAR_TURN, MIRROR_TURN, BRAKE, REFLECTOR, PROJECTOR = range(13)


def source_mesh():
  points, faces, groups = [], [], []
  for line in SOURCE.read_text().splitlines():
    vals = line.split()
    if not vals:
      continue
    if vals[0] == 'v':
      points.append([float(s) for s in vals[1:]])
    elif vals[0] == 'usemtl':
      material = vals[1]
    elif vals[0] == 'f':
      faces.append([int(s.split('/')[0])-1 for s in vals[1:]])
      groups.append(material)
  return np.array(points), np.array(faces), groups


def classify(points, faces, groups):
  # Use original connected components. The windshield and headlamp inserts
  # still have their own topology in the cluster OBJ despite shared materials.
  parent = list(range(len(faces)))
  def root(i):
    while parent[i] != i:
      parent[i] = parent[parent[i]]
      i = parent[i]
    return i
  seen = {}
  for i, triangle in enumerate(faces):
    for vertex in triangle:
      key = groups[i], vertex
      parent[root(i)] = root(seen.setdefault(key, i))
  components = defaultdict(list)
  for i in range(len(faces)):
    components[root(i)].append(i)
  kinds = np.zeros(len(faces), dtype=int)
  for indices in components.values():
    tris = points[faces[indices]]
    lo, hi = tris.min(axis=(0,1)), tris.max(axis=(0,1))
    group = groups[indices[0]]
    for i, (x, y, z) in zip(indices, tris.mean(axis=1)):
      if group == 'body':
        kind = GLASS if lo[1] > .06 and hi[1] < .29 and lo[2] > .68 and hi[2] > .97 else PAINT
      elif group == 'light':
        if hi[1] < 0:
          kind = REAR_TURN if abs(x) > .31 else ALLOY
        elif hi[1] < .2:
          kind = MIRROR_TURN
        else:
          kind = FRONT_TURN if lo[2] > .495 else HEAD
      elif group == 'stop_light':
        kind = BRAKE if z > .51 else REFLECTOR
      elif group == 'Material':
        kind = ALLOY
      elif group == 'Material.003' and lo[2] < .003 and hi[2] < .51 and hi[0]-lo[0] < .15:
        kind = RUBBER
      elif group == 'Material.003' and lo[2] > .05 and hi[2] < .48 and hi[0]-lo[0] < .14:
        kind = DARK_ALLOY
      elif abs(x) > .405 and .122 < y < .173 and .745 < z < .8:
        kind = PAINT
      elif z > .70 and (.28 < abs(x) < .385 or (y < -.27 and abs(x) < .29)):
        kind = GLASS
      else:
        kind = TRIM
      kinds[i] = kind
  return kinds


def wheels(points, faces, kinds):
  # Polished rim lips and paired machined blades on the existing black wheel
  # components. Real metres, with hubs fitted to the original axles.
  points, faces, kinds = points.tolist(), faces.tolist(), kinds.tolist()
  for sign in (-1,1):
    for cy in (-.2956*4.68,.3179*4.68):
      def panel(material, ring):
        first = len(points)
        for radius, angle, offset in ring:
          points.append([sign*offset, cy+radius*cos(angle), .365+radius*sin(angle)])
        for j in range(2,len(ring)):
          faces.append([first,first+j-1,first+j] if sign > 0 else [first,first+j,first+j-1])
          kinds.append(material)
      for i in range(64):
        a,b = i*pi/32, (i+1)*pi/32
        panel(ALLOY,[(.244,a,.958),(.256,a,.955),(.256,b,.955),(.244,b,.958)])
        panel(DARK_ALLOY,[(.048,a,.959),(.244,a,.957),(.244,b,.957),(.048,b,.959)])
        panel(ALLOY,[(0,a,.969),(.042,a,.967),(.042,b,.967)])
      for i in range(5):
        a = 2*pi*i/5+.17
        panel(ALLOY,[(.043,a-.24,.965),(.245,a+.06,.963),(.245,a+.34,.963),(.083,a+.12,.965)])
        panel(ALLOY,[(.060,a+.17,.965),(.245,a+.45,.963),(.245,a+.57,.963),(.075,a+.31,.965)])
    def lens_strip(material, curve, height):
      # Tight-fitting inserts follow the sloped faces of the cluster's original
      # lens components in their native, independently normalized axes.
      first = len(points)
      for i,(x,y,z) in enumerate(curve):
        for dz in (0,-height):
          points.append([sign*x*2.18,y*4.68,(z+dz)*1.455])
        if i:
          n = first+2*i
          faces.extend([[n-2,n,n+1],[n-2,n+1,n-1]])
          kinds.extend([material,material])
    lens_strip(FRONT_TURN,[(.199,.484,.469),(.229,.482,.48),(.27,.477,.493),(.31,.469,.511),(.35,.455,.532),(.384,.443,.545),(.408,.425,.557),(.426,.393,.58)],.014)
    lens_strip(PROJECTOR,[(.255,.482,.465),(.284,.479,.47),(.318,.470,.48)],.009)
    lens_strip(PROJECTOR,[(.33,.465,.481),(.354,.456,.488),(.379,.446,.498)],.009)
    lens_strip(MIRROR_TURN,[(.431,.168,.743),(.456,.157,.742),(.47,.145,.742),(.478,.131,.742),(.478,.124,.74)],.012)
  return np.asarray(points), np.asarray(faces), np.asarray(kinds)


def bake():
  points, faces, groups = source_mesh()
  kinds = classify(points, faces, groups)
  points, faces, kinds = wheels(points * [2.18,4.68,1.455], faces, kinds)
  triangles = points[faces]
  area = np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0])
  normals = area / np.maximum(np.linalg.norm(area,axis=1,keepdims=True),1e-12)
  connected = defaultdict(list)
  keys = [tuple(np.round(p*100000).astype(int)) for p in points]
  for i, triangle in enumerate(faces):
    for vertex in triangle:
      connected[keys[vertex],kinds[i]].append(i)
  out = bytearray()
  indices, table = [], {}
  for i, triangle in enumerate(faces):
    for vertex in triangle:
      nearby = connected[keys[vertex],kinds[i]]
      smooth = np.asarray(nearby)[normals[nearby]@normals[i] > .68]
      normal = normals[smooth].sum(axis=0)
      normal /= max(np.linalg.norm(normal),1e-12)
      data = struct.pack('<hhhbbbB', *np.rint(points[vertex]*4096).astype(int),
                         *np.rint(normal*127).astype(int), kinds[i])
      if data not in table:
        table[data] = len(table)
        out.extend(data)
      indices.append(table[data])
  assert len(table) < 65536
  header = struct.pack('<4sII', b'EV61', len(table), len(indices))
  (HERE/'parked-car.bin').write_bytes(header + out + np.array(indices,dtype='<u2').tobytes())
  print(f'{len(table)} vertices, {len(indices)//3} triangles')


if __name__ == '__main__':
  bake()
