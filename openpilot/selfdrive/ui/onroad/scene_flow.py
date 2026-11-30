"""Display-only motion from feature correspondences on consecutive classified objects."""

from dataclasses import dataclass
import math

import numpy as np

from openpilot.selfdrive.ui.onroad.scene_motion import compatible_kind


@dataclass
class Surface:
  kind: str
  box: tuple
  ground: tuple
  corners: np.ndarray | None
  appearance: np.ndarray | None
  direction: float | None = None
  history: tuple = ()
  axial_unresolved: bool = False
  ambiguous: bool = False


def surface(kind, box, ground, gray, color):
  import cv2

  height, width = gray.shape
  x, y, w, h = box
  left, top = max(0, int((x + 0.15 * w) * width)), max(0, int((y + 0.12 * h) * height))
  right, bottom = min(width, int((x + 0.85 * w) * width)), min(height, int((y + 0.86 * h) * height))
  corners = None
  appearance = None
  if right - left >= 8 and bottom - top >= 8:
    corners = cv2.goodFeaturesToTrack(gray[top:bottom, left:right], 32, 0.012, 2.5)
    roi = color[top:bottom, left:right]
    hist = cv2.calcHist([roi], [0, 1, 2], None, [8, 3, 4], [0, 180, 0, 256, 0, 256])
    appearance = np.sqrt(hist.ravel() / roi.shape[0] / roi.shape[1])
    if corners is not None:
      corners += np.float32([left, top])
  return Surface(kind, box, ground, corners, appearance)


def match_cost(old, new, dt, frame):
  if not compatible_kind(old.kind, new.kind):
    return None
  x, y, w, h = old.box
  X, Y, W, H = new.box
  if not (0.55 < W / w < 1.8 and 0.55 < H / h < 1.8):
    return None
  gap_x, gap_y = abs(x + w / 2 - X - W / 2), abs(y + h / 2 - Y - H / 2)
  if gap_y > 0.035 + 0.55 * max(H, h):
    return None
  long_step = gap_x > 0.03 + 1.5 * max(W, w)
  if long_step:
    max_speed = 6 if new.kind == 'person' else 16 if new.kind == 'bicycle' else 25
    if (
      dt < 0.35
      or old.appearance is None
      or new.appearance is None
      or old.corners is None
      or len(old.corners) < 6
      or frame.focal_length <= 0
      or gap_x * frame.size[0] / frame.focal_length * min(old.ground[0], new.ground[0]) > max_speed * dt
    ):
      return None
  cost = math.hypot(gap_x / (0.03 + max(W, w)), gap_y / (0.03 + max(H, h))) + abs(math.log(W / w)) + abs(math.log(H / h))
  if old.appearance is not None and new.appearance is not None:
    similarity = float(old.appearance @ new.appearance)
    if similarity < (0.7 if long_step else 0.42):
      return None
    cost += 1.4 * (1 - similarity)
  return cost, long_step


def optical_heading(old, new, before, after, frame, transform, dt, shape):
  import cv2

  # A partial affine estimates translation, scale and in-plane rotation from visible
  # texture. Use only matches spread across the object and supported in both images.
  if len(before) < 6:
    return None
  matrix, support = cv2.estimateAffinePartial2D(before, after, method=cv2.RANSAC, ransacReprojThreshold=1.35)
  if matrix is None or support is None:
    return None
  valid = support.ravel().astype(bool)
  if valid.sum() < max(6, 0.65 * len(valid)):
    return None
  before, after = before[valid], after[valid]
  h, w = shape
  spans = np.ptp(before, axis=0)
  if max(spans) < 7 or spans[0] < max(3, 0.18 * w * old.box[2]) or spans[1] < max(3, 0.14 * h * old.box[3]):
    return None
  scale = math.hypot(matrix[0, 0], matrix[1, 0])
  if not 0.55 < scale < 1.8 or abs(matrix[1, 0]) > 0.16:
    return None
  sensor = np.asarray(frame.size) / [w, h]
  ray0 = frame.inverse @ (*tuple(before.mean(axis=0) * sensor), 1.0)
  ray1 = frame.inverse @ (*tuple(after.mean(axis=0) * sensor), 1.0)
  f, r = new.ground
  if min(ray0[0], ray1[0]) < 0.25:
    return None
  # Corresponding body features share camera depth change. Project rays into
  # the calibrated frame before compensating the vehicle's translation and yaw.
  z = f / ray1[0]
  f1, r1 = ray1[:2] * z
  f0, r0 = ray0[:2] * z * scale
  f0, r0 = transform(f0, r0)
  df, dr = f1 - f0, r1 - r0
  # A feature on the visible front/side is closer than the ground reference.
  # Under ego translation its expansion can resemble slow longitudinal motion.
  body_depth = 0.45 if new.kind in ('person', 'bicycle', 'motorcycle') else 2.5
  new.axial_unresolved |= math.hypot(df, dr) < 0.10 + 0.006 * f + body_depth * abs(scale - 1)
  # Require the observed contact locations to independently support the sign.
  old_f, old_r = transform(*old.ground)
  observed = r - old_r
  if (
    not 0.7 < scale < 1.4
    or dr * observed <= 0
    or abs(dr) < 0.14 + 0.006 * f
    or abs(dr) / dt < 0.55
    or abs(df) > 0.90 * abs(dr)
    or abs(f - old_f) > abs(dr) + 0.30 + 0.045 * f
  ):
    return None
  return math.atan2(dr, df)


def ground_heading(samples):
  # Independent evidence when texture is scarce: ground contact and angular
  # travel must move consistently in a unique sequence of image rectangles.
  if len(samples) < 3:
    return None
  newest, oldest = samples[-1], samples[0]
  if newest[0] - oldest[0] < 0.45:
    return None
  forward = np.array([f for _, f, _ in samples])
  right = np.array([r for _, _, r in samples])
  bearing = np.unwrap(np.arctan2(right, forward))
  elapsed = newest[0] - oldest[0]
  side = right[-1] - right[0]
  angular = (bearing[-1] - bearing[0]) * np.median(forward)
  along = forward[-1] - forward[0]
  if abs(side) < 0.34 + 0.012 * newest[1] or abs(side) < 0.55 * elapsed or abs(along) >= abs(side) or angular * side <= 0 or abs(angular) < 0.65 * abs(side):
    return None
  steps = np.diff(right) * np.sign(side)
  angular_steps = np.diff(bearing) * np.sign(side)
  if min(steps) < -0.05 or steps[-1] < 0.06 or min(angular_steps) < -0.003 or angular_steps[-1] <= 0.001:
    return None
  return math.atan2(side, along)


class CrossingFlow:
  def __init__(self):
    self.clear()

  def clear(self):
    self.gray = None
    self.surfaces = []
    self.stamp = self.ego = None

  def update(self, frame, boxes, tracks):
    import cv2

    if (
      not tracks
      or frame.image is None
      or frame.inverse is None
      or frame.ego is None
      or not all(math.isfinite(x) for x in frame.ego)
      or not 0 <= frame.ego[0] < 65
      or abs(frame.ego[1]) >= 1.5
    ):
      self.clear()
      return tracks
    gray = cv2.cvtColor(frame.image, cv2.COLOR_BGR2GRAY)
    color = cv2.cvtColor(frame.image, cv2.COLOR_BGR2HSV)
    current = [surface(kind, box, (f, r), gray, color) for box, (kind, f, r, _) in zip(boxes, tracks, strict=True)]
    for item in current:
      item.history = ((frame.stamp, *item.ground),)
    dt = frame.stamp - self.stamp if self.stamp is not None else 0
    if self.gray is not None and self.gray.shape == gray.shape and 0.08 <= dt <= 0.85 and current and self.surfaces:
      self.measure(gray, current, frame, dt)
    self.gray, self.surfaces, self.stamp, self.ego = gray, current, frame.stamp, frame.ego
    result = []
    for (kind, f, r, heading), item in zip(tracks, current, strict=True):
      if item.direction is not None:
        heading = item.direction
      elif item.ambiguous or (item.axial_unresolved and heading is not None and abs(math.cos(heading)) > 0.75):
        heading = None
      result.append((kind, f, r, heading))
    return result

  def measure(self, gray, current, frame, dt):
    import cv2

    old_choices = [[] for _ in self.surfaces]
    new_choices = [[] for _ in current]
    long_steps = set()
    distant = []
    for j, new in enumerate(current):
      for i, old in enumerate(self.surfaces):
        match = match_cost(old, new, dt, frame)
        if match is not None:
          cost, long_step = match
          if long_step:
            distant.append((i, j, cost))
          else:
            old_choices[i].append((cost, j))
            new_choices[j].append((cost, i))
    # A wider search may only link two locally unmatched observations. It
    # cannot displace an existing local identity or clear a local ambiguity.
    local_old = {i for i, choices in enumerate(old_choices) if choices}
    local_new = {j for j, choices in enumerate(new_choices) if choices}
    for i, j, cost in distant:
      if i not in local_old and j not in local_new:
        long_steps.add((i, j))
        old_choices[i].append((cost, j))
        new_choices[j].append((cost, i))
    pairs, src, guessed = [], [], []
    height, width = gray.shape
    pixels = np.float32([width, height])
    speed, rate = ((a + b) / 2 for a, b in zip(self.ego, frame.ego, strict=True))
    yaw = rate * dt
    c, s = math.cos(yaw), math.sin(yaw)
    travel, turn = (s / rate * speed, (1 - c) / rate * speed) if abs(rate) > 0.0001 else (speed * dt, 0.0)

    def previous(f, r):
      return c * (f - travel) + s * (r - turn), -s * (f - travel) + c * (r - turn)

    def unique(choices):
      choices.sort()
      if choices and (len(choices) == 1 or choices[1][0] - choices[0][0] >= 0.20):
        return choices[0][1]
      return None

    old_best = [unique(choices) for choices in old_choices]
    for j, choices in enumerate(new_choices):
      i = unique(choices)
      if i is None or old_best[i] != j:
        current[j].ambiguous = bool(choices)
        continue
      old, new = self.surfaces[i], current[j]
      history = tuple((t, *previous(f, r)) for t, f, r in old.history if frame.stamp - t < 1.25)
      if (i, j) not in long_steps:
        new.history = history + new.history
        new.direction = ground_heading(new.history)
      else:
        # An isolated distant look-alike is insufficient; require matching
        # image texture and displacement in both calibrated observations below.
        new.ambiguous = True
      # A close vehicle looming as our car approaches can shift its detected
      # ground contact by part of a body length, even if it remains parked.
      # Corroborate an axial arrow when both body dimensions have changed scale.
      if speed > 1 and new.kind in ('car', 'van', 'bus', 'truck'):
        zoom_w = new.box[2] / old.box[2] - 1
        zoom_h = new.box[3] / old.box[3] - 1
        if zoom_w * zoom_h > 0:
          motion = math.dist(new.ground, history[-1][1:])
          new.axial_unresolved = motion < 0.10 + 0.006 * new.ground[0] + 2.5 * min(abs(zoom_w), abs(zoom_h))
      if old.corners is None or len(old.corners) < 6:
        continue
      x, y, w, h = old.box
      X, Y, W, H = new.box
      initial = ((old.corners / pixels - [x, y]) * [W / w, H / h] + [X, Y]) * pixels
      pairs.append((old, new, len(old.corners)))
      src.append(old.corners)
      guessed.append(initial)
    if not pairs:
      return
    src = np.concatenate(src)
    guessed = np.float32(np.concatenate(guessed))
    options = {'winSize': (15, 15), 'maxLevel': 2, 'flags': cv2.OPTFLOW_USE_INITIAL_FLOW}
    dest, good, _ = cv2.calcOpticalFlowPyrLK(self.gray, gray, src, guessed, **options)
    back, kept, _ = cv2.calcOpticalFlowPyrLK(gray, self.gray, dest, src.copy(), **options)
    valid = good.ravel().astype(bool) & kept.ravel().astype(bool) & (np.linalg.norm((back - src)[:, 0], axis=1) < 0.85)
    start = 0
    for old, new, count in pairs:
      idx = slice(start, start + count)
      start += count
      before, after = src[idx, 0], dest[idx, 0]
      x, y, w, h = new.box
      point = after / pixels
      keep = valid[idx] & (point[:, 0] > x + 0.05 * w) & (point[:, 0] < x + 0.95 * w) & (point[:, 1] > y + 0.04 * h) & (point[:, 1] < y + 0.96 * h)
      optical = optical_heading(old, new, before[keep], after[keep], frame, previous, dt, gray.shape)
      if optical is not None:
        new.direction = optical
