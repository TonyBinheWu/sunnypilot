"""Bake the owner's black and machined split-spoke wheels on the MQ4 facelift.

The input is the fixed chassis section of the packed Sorento. Retain the
imported tyre, including its contact patch, track and sidewall profile.
"""
from math import cos, sin, tau

import numpy as np

VERTEX = np.dtype([('p', '<i2', 3), ('n', 'i1', 3), ('m', 'u1')])
BLACK, ROTOR, CUT, TYRE, GRAPHITE = 1, 2, 3, 6, 7


def rim():
  # Model one wheel in mm. Local y increases towards the visible face.
  faces, slots = [], []

  def face(material, *points):
    for i in range(1, len(points) - 1):
      faces.append([points[0], points[i], points[i + 1]])
      slots.append(material)

  def lathe(profile, count, x=0, z=0):
    # Each station gives the radius, depth and material of the following strip.
    def point(i, r, y):
      a = tau * i / count
      return x + r * cos(a), y, z + r * sin(a)

    for (r, y, mat), (s, h, _) in zip(profile[:-1], profile[1:], strict=True):
      for i in range(count):
        face(mat, point(i, r, y), point(i+1, r, y), point(i+1, s, h), point(i, s, h))

  # Lip, chamfer, recessed barrel, brake rotor, hub and centre cap.
  lathe([(278, -108, BLACK), (278, 105, GRAPHITE), (287, 115, CUT),
         (287, 120, CUT), (280, 120, GRAPHITE), (274, 114, BLACK), (274, -108, None)], 80)
  # A recessed shadow surface keeps bright scenery out of the wheel well.
  lathe([(276, -104, BLACK), (0, -104, None)], 40)
  lathe([(191, 28, BLACK), (191, 51, ROTOR), (78, 51, BLACK), (78, 81, None)], 48)
  lathe([(89, 60, BLACK), (87, 84, GRAPHITE), (81, 88, BLACK), (73, 85, GRAPHITE),
         (40, 85, BLACK), (37, 93, CUT), (35, 94, GRAPHITE), (0, 94, None)], 40)
  for i in range(5):
    a = tau * i / 5
    lathe([(17, 86, BLACK), (10, 87, GRAPHITE), (10, 93, ROTOR), (0, 93, None)], 8, 56*cos(a), 56*sin(a))

  # Twin chevrons on the centre cap.
  for sign in (-1, 1):
    for x in (-7, 10):
      a = -19 if x < 0 else -4
      face(CUT, (a, 95, sign*4), (x+10, 95, sign*4), (x+7, 95, sign*7), (a, 95, sign*7))
      face(CUT, (x+10, 95, sign*4), (x-5, 95, sign*20), (x-9, 95, sign*20), (x+3, 95, sign*7))

  # Ten forked pairs. The cut at each shoulder is diagonal, exposing
  # the polished aluminium only on the outer portion of each blade.
  for i in range(10):
    angle = tau * i / 10
    c, s = cos(angle), sin(angle)

    def point(radial, offset, depth, c=c, s=s):
      return radial*c - offset*s, depth, radial*s + offset*c

    for side in (-1, 1):
      rows = []
      for r, inner, outer, y, skew in [(72, 0, 21, 84, 0), (102, 6, 26, 106, 0),
                                       (199, 12, 31, 115, 11), (280, 17, 38, 119.7, 0)]:
        rows.append([point(r+skew, side*inner, y-27), point(r+skew, side*inner, y-3),
                     point(r+skew, side*(inner+3), y), point(r-skew, side*(outer-3), y),
                     point(r-skew, side*outer, y-3), point(r-skew, side*outer, y-27)])
      for k, (a, b) in enumerate(zip(rows[:-1], rows[1:], strict=True)):
        for j, mat in enumerate((BLACK, GRAPHITE, CUT if k == 2 else GRAPHITE, BLACK, BLACK, BLACK)):
          u = (j+1) % 6
          face(mat, a[j], b[j], b[u], a[u])
      face(BLACK, *rows[0])

  vertices = np.asarray(faces)
  normals = np.cross(vertices[:, 1]-vertices[:, 0], vertices[:, 2]-vertices[:, 0])
  norm = np.linalg.norm(normals, axis=1)
  valid = norm > 1e-6
  return vertices[valid], normals[valid] / norm[valid, None], np.asarray(slots)[valid]


def replace_rims(chassis):
  triangles = np.frombuffer(chassis, dtype=VERTEX).reshape(-1, 3)
  x, y, z = triangles['p'].astype(float).transpose(2, 0, 1)
  radius = np.hypot(x - np.where(x > 0, 14825, -13325), z - 3705.5)
  inside = ((radius < 2910) & (np.abs(y) > 7000)).all(axis=1)
  remove = inside & np.isin(triangles['m'][:, 0], [BLACK, ROTOR, GRAPHITE, CUT])
  if remove.sum() != 10503:
    raise ValueError('Unexpected original MQ4 rim geometry')
  body = bytearray(triangles[~remove].tobytes())
  vertices, normals, materials = rim()
  packed = np.empty(vertices.shape[:2], dtype=VERTEX)
  packed['m'] = materials[:, None]
  for axle, track in [(14825, 8230), (-13325, 8280)]:
    for side in (-1, 1):
      packed['p'] = np.rint(vertices * [10, side*10, 10] + [axle, side*track, 3705.5])
      packed['n'] = np.rint(normals[:, None] * [127, side*127, 127])
      body.extend(packed.tobytes())
  return body
