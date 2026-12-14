"""Offline evidence only. Coordinates in metres: right, down, forward."""
from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass
class Camera:
  K: np.ndarray
  D: np.ndarray
  R: np.ndarray  # optical to common level frame
  C: np.ndarray  # optical centre, ground plane y = 0
  model: str
  size: tuple

  def __post_init__(self):
    self.K, self.D, self.R, self.C = [np.asarray(a, dtype=float) for a in (self.K, self.D, self.R, self.C)]
    if (self.K.shape != (3, 3) or self.R.shape != (3, 3) or self.C.shape != (3,) or
        not all(np.isfinite(a).all() for a in (self.K, self.D, self.R, self.C)) or
        not np.allclose(self.R.T @ self.R, np.eye(3), atol=1e-5) or np.linalg.det(self.R) < .999 or
        not .5 <= -self.C[1] <= 3 or min(self.K[0, 0], self.K[1, 1]) <= 0 or
        self.model not in ('fisheye', 'pinhole') or self.D.shape not in ((4,), (5,), (8,)) or
        (self.model == 'fisheye' and self.D.size != 4)):
      raise ValueError('invalid camera calibration')

  def ray(self, pixel):
    u, v = pixel
    if not (0 < u < self.size[0]-1 and 0 < v < self.size[1]-1):
      return None
    undistort = cv2.fisheye.undistortPoints if self.model == 'fisheye' else cv2.undistortPoints
    x, y = undistort(np.array([[[u, v]]], dtype=float), self.K, self.D).ravel()
    ray = self.R @ [x, y, 1.]
    if not np.isfinite(ray).all() or max(abs(x), abs(y)) > 5 or ray[2] <= 0:
      return None
    return ray / np.linalg.norm(ray)

  def ground(self, pixel):
    # Only an independently observed tyre/foot contact on a verified level surface.
    ray = self.ray(pixel)
    if ray is None or ray[1] <= .03:
      return None
    point = self.C - self.C[1] / ray[1] * ray
    return point[[0, 2]] if 0 < point[2] <= 40 else None


def triangulate(a, b, matches, skew_ns):
  """Matched feature pixels on one object, never centres of detection boxes."""
  if abs(skew_ns) > 2_000_000 or np.linalg.norm(a.C-b.C) < .001:
    return None
  points = []
  for u, v, s, t in np.unique(np.asarray(matches, dtype=float).reshape(-1, 4), axis=0):
    left, right = a.ray((u, v)), b.ray((s, t))
    if left is None or right is None:
      continue
    # Reject parallax below a conservative three-pixel angular noise floor.
    if np.linalg.norm(np.cross(left, right)) < 3 / min(a.K[0, 0], b.K[0, 0]):
      continue
    l, r = np.linalg.lstsq(np.column_stack([left, -right]), b.C-a.C, rcond=None)[0]
    p, q = a.C + l*left, b.C + r*right
    if min(l, r) > 0 and np.linalg.norm(p-q) < .01 and 0 < p[2] <= 150:
      points.append((p+q)/2)
  if len(points) < 3:
    return None
  z = np.array(points)[:, 2]
  median = np.median(z)
  if np.count_nonzero(abs(z-median) <= .1*median) < max(3, .75*len(z)):
    return None
  return float(median)


class Tracks:
  """Short-lived Kalman tracks. Predictions are private association state only."""
  def __init__(self):
    self.ids = 0
    self.active = {}
    self.last = None

  def update(self, stamp, calibration, items, odometry):
    if self.last and stamp <= self.last[0]:
      return []
    if (not self.last or calibration != self.last[1] or stamp-self.last[0] > 300_000_000 or
        odometry is None or not np.isfinite(odometry).all()):
      self.active.clear()
    dt = (stamp-self.last[0])/1e9 if self.last else 0.
    self.last = stamp, calibration
    for uid, (kind, seen, x, cov) in list(self.active.items()):
      if stamp-seen > 300_000_000:
        del self.active[uid]
        continue
      dx, dz, yaw = odometry
      c, s = math.cos(yaw), math.sin(yaw)
      rot = np.array([[c, -s], [s, c]])
      F = np.block([[rot, dt*rot], [np.zeros((2, 2)), rot]])
      x[:2] -= [dx, dz]
      self.active[uid] = kind, seen, F@x, F@cov@F.T + np.diag([.04, .09, 1., 1.])
    # Unique same-class proximity across lenses. Never guess among adjacent candidates.
    def near(i, j):
      a, b = items[i], items[j]
      return a[0] == b[0] and a[1] != b[1] and np.linalg.norm(a[2]-b[2]) < .8
    pairs = [[j for j in range(len(items)) if near(i, j)] for i in range(len(items))]
    groups = []
    for i, (kind, lens, pos, index) in enumerate(items):
      if pairs[i]:
        j = pairs[i][0]
        if len(pairs[i]) != 1 or len(pairs[j]) != 1 or j < i:
          continue
        groups.append((kind, (pos+items[j][2])/2, [index, items[j][3]]))
      else:
        groups.append((kind, pos, [index]))
    candidates = [[uid for uid, (k, _, x, _) in self.active.items() if k == kind and np.linalg.norm(x[:2]-pos) < 1.6]
                  for kind, pos, _ in groups]
    out = []
    for (kind, pos, indices), ids in zip(groups, candidates, strict=True):
      if len(ids) > 1 or (ids and sum(ids[0] in c for c in candidates) != 1):
        continue
      if ids:
        uid = ids[0]
        _, _, x, cov = self.active[uid]
        gain = cov[:, :2] @ np.linalg.inv(cov[:2, :2] + np.diag([.16, .36]))
        x = x + gain @ (pos-x[:2])
        cov = cov - gain @ cov[:2, :]
      else:
        self.ids += 1
        uid = self.ids
        x, cov = np.r_[pos, 0., 0.], np.diag([.16, .36, 16., 16.])
      self.active[uid] = kind, stamp, x, cov
      out.append(dict(id=uid, kind=kind, estimated_right_forward=x[:2].tolist(), observations=indices))
    return out


def feature_pairs(nv12, windows, size):
  """Offline only. Mutual, ratio-tested SIFT matches inside the two sets of boxes."""
  if {w[-1] for w in windows.values()} != {'road', 'wide'}:
    return []
  points, descriptors = [], []
  sift = cv2.SIFT_create(nfeatures=512)
  for im, lens in zip(nv12, ('road', 'wide'), strict=True):
    y = im[:size[1], :size[0]]
    mask = np.zeros(y.shape, np.uint8)
    for x, top, r, b, name in windows.values():
      if lens == name:
        dx, dy = (r-x)*.1, (b-top)*.1
        mask[int(top+dy):int(b-dy), int(x+dx):int(r-dx)] = 255
    keys, desc = sift.detectAndCompute(y, mask)
    if desc is None or len(keys) < 3:
      return []
    points.append(keys)
    descriptors.append(desc)
  def unique(a, b):
    return {(m.queryIdx, m.trainIdx) for m, n in cv2.BFMatcher().knnMatch(a, b, k=2) if m.distance < .7*n.distance}
  reverse = unique(*descriptors[::-1])
  return [(*points[0][i].pt, *points[1][j].pt) for i, j in unique(*descriptors) if (j, i) in reverse]


def fuse(record, sample, rig, tracks, size):
  """Join independent, same-exposure evidence to a replay result."""
  if not record.get('calibration') or record['calibration'] != rig['id'] or 'cost_ms' not in record:
    return
  cameras = {name: Camera(**rig[name]) for name in ('road', 'wide')}
  if any(tuple(cam.size) != size for cam in cameras.values()):
    raise ValueError('calibration raster mismatch')
  observations = record['observations']
  items = []
  windows = {}
  for i, obs in enumerate(observations):
    if obs['kind'] not in ('person', 'motorcycle', 'bicycle', 'car', 'bus', 'truck'):
      continue
    lens = obs.get('lens', 'road')
    x, y, w, h = np.array(obs['box']) * (*size, *size)
    if x <= 0 or y <= 0 or x+w >= size[0] or y+h >= size[1]:
      continue
    windows[i] = (x, y, x+w, y+h, lens)
  def owner(lens, u, v):
    found = [i for i, (x, y, r, b, name) in windows.items() if name == lens and x <= u <= r and y <= v <= b]
    return found[0] if len(found) == 1 else None

  contacts = {}
  if 'level_ground' in sample and sample['level_ground'].item() is True:
    for lens, cam in cameras.items():
      for u, v in sample.get(lens+'_contacts', []):
        i = owner(lens, u, v)
        if i is not None:
          _, y, _, b, _ = windows[i]
          point = cam.ground((u, v))
          if v >= b-.2*(b-y) and point is not None:
            contacts.setdefault(i, []).append(point)
  for i, values in contacts.items():
    if len(values) == 1:
      items.append((observations[i]['kind'], windows[i][-1], values[0], i))
  delta = sample.get('odometry')
  if delta is not None and (np.shape(delta) != (3,) or not tracks.last or
                            int(sample.get('odometry_from_eof', -1)) != tracks.last[0]):
    delta = None
  record['ground_estimates'] = tracks.update(record['eof'], rig['id'], items, delta)
  if 'wide_eof' in record:
    paired = {}
    matches = sample.get('feature_matches')
    if matches is None:
      matches = feature_pairs(sample['nv12'], windows, size) if 'nv12' in sample else []
    for u, v, s, t in matches:
      i, j = owner('road', u, v), owner('wide', s, t)
      if i is not None and j is not None and observations[i]['kind'] == observations[j]['kind']:
        paired.setdefault((i, j), []).append((u, v, s, t))
    for (i, j), matches in paired.items():
      if sum(a == i or b == j for a, b in paired) != 1:
        continue
      depth = triangulate(cameras['road'], cameras['wide'], matches, record['wide_eof']-record['eof'])
      if depth is not None:
        record.setdefault('stereo_estimates', []).append(dict(observations=[i, j], forward_m=depth))
  if ('bsm' in sample and sample['bsm'].shape == (2,) and sample['bsm'].dtype == np.bool_ and
      'bsm_valid' in sample and sample['bsm_valid'].item() is True and 0 <= record['eof']-int(sample.get('bsm_ns', -1)) <= 100_000_000
      and int(sample.get('bsm_ns', -1)) > 0):
    record['oem_blind_spot_left_right'] = sample['bsm'].tolist()
