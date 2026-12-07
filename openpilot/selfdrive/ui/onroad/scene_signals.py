"""Locate stationary, elevated signal heads from calibrated camera rays and measured ego motion."""

from dataclasses import dataclass
import math

import numpy as np


def lamp_sample(image, box):
  """Return the visible lamp colour and its position along the housing, or unknown."""
  import cv2

  x, y, w, h = box
  ih, iw = image.shape[:2]
  crop = image[round(y * ih) : round((y + h) * ih), round(x * iw) : round((x + w) * iw)]
  if min(crop.shape[:2]) < 5:
    return 'unknown', 0.5
  hue, sat, val = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
  if np.mean(val < 115) < 0.20:
    return 'unknown', 0.5
  lit = (sat > 95) & (val >= max(105, float(np.median(val)) + 32))
  lamps = []
  for color, hues in (('red', (hue <= 8) | (hue >= 170)), ('yellow', (hue >= 16) & (hue <= 34)), ('green', (hue >= 42) & (hue <= 95))):
    count, _, stats, centers = cv2.connectedComponentsWithStats((lit & hues).astype(np.uint8))
    for k in range(1, count):
      left, top, width, height, area = stats[k]
      if (
        2 <= min(width, height)
        and max(width, height) <= 2.6 * min(width, height)
        and max(3, 0.01 * val.size) <= area <= 0.32 * val.size
        and area >= 0.4 * width * height
        and left > 0
        and top > 0
        and left + width < val.shape[1]
        and top + height < val.shape[0]
      ):
        axis = 0 if crop.shape[1] > crop.shape[0] else 1
        lamps.append((color, (centers[k][axis] + 0.5) / crop.shape[1 - axis]))
  return lamps[0] if len(lamps) == 1 else ('unknown', 0.5)


@dataclass
class Head:
  rays: tuple
  position: np.ndarray | None
  horizontal: bool
  lamp: tuple
  scale: float
  seen: float


def intersection(rays):
  """Recover metric depth from motion and reject inconsistent image observations."""
  if len(rays) < 3:
    return None
  origins, directions, scales = (np.asarray(v) for v in zip(*rays, strict=True))
  baseline = np.linalg.norm(origins[-1] - origins[0])
  if baseline < 2.0:
    return None
  parallax = np.linalg.norm(np.cross(directions[0], directions[-1]))
  if parallax >= 0.023:
    perpendicular = np.eye(3) - directions[:, :, None] * directions[:, None, :]
    point, _, rank, _ = np.linalg.lstsq(perpendicular.sum(axis=0), (perpendicular @ origins[:, :, None]).sum(axis=0)[:, 0], rcond=1e-6)
    if rank != 3:
      return None
  else:
    # On a nearly head-on approach the bearing changes little. Fit one
    # physical housing size to the observed angular expansion and translation.
    if len(rays) < 5 or baseline < 4.0 or scales.min() < 0.015 or scales[-1] < 1.25 * scales[0]:
      return None
    scaled = directions / scales[:, None]
    offsets = scaled - scaled.mean(axis=0)
    size = -np.sum((origins - origins.mean(axis=0)) * offsets) / np.sum(offsets**2)
    estimates = origins + size * scaled
    point = estimates.mean(axis=0)
    if not 0.30 <= size <= 2.8 or np.max(np.linalg.norm(estimates - point, axis=1)) > 0.10 * baseline:
      return None
  delta = point - origins
  depth = np.sum(delta * directions, axis=1)
  if (depth < 2.0).any() or (np.linalg.norm(np.cross(delta, directions), axis=1) > 0.007 * depth).any():
    return None
  return point


class SignalHeads:
  def __init__(self):
    self.origin = np.zeros(3)
    self.yaw = 0.0
    self.ego = self.stamp = None
    self.heads = []

  def update(self, frame, boxes):
    ego = frame.ego
    if frame.inverse is None or not frame.calibration or not frame.focal_length > 0 or ego is None or not (0 <= ego[0] < 65 and abs(ego[1]) < 1.5):
      self.stamp = self.ego = None
      self.heads = []
      return ()
    dt = frame.stamp - self.stamp if self.stamp is not None else 0.0
    if not 0 < dt <= 0.85 or self.ego is None:
      self.heads = []
      self.yaw = 0.0
      self.origin.fill(0.0)
    else:
      angle = (self.ego[1] + ego[1]) * 0.5 * dt
      travel = (self.ego[0] + ego[0]) * 0.5 * dt
      self.origin[:2] += travel * np.array([math.cos(self.yaw + angle / 2), math.sin(self.yaw + angle / 2)])
      self.yaw += angle
    self.origin[2] = frame.calibration[-1]
    self.ego, self.stamp = ego, frame.stamp
    self.heads = [head for head in self.heads if frame.stamp - head.seen <= 0.85]
    c, s = math.cos(self.yaw), math.sin(self.yaw)
    world_from_car = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, -1.0]])  # camera down -> world up
    observations = []
    for box in boxes[:12]:
      x, y, w, h = box
      if not (0 < x < x + w < 1 and 0 < y < y + h < 1):
        continue
      u, v = (x + w / 2) * frame.size[0], (y + h / 2) * frame.size[1]
      if frame.name == 'wide' and math.hypot(u - frame.size[0] / 2, v - frame.size[1] / 2) > 0.6 * frame.focal_length:
        continue
      ray = frame.inverse @ [u, v, 1.0]
      if not np.isfinite(ray).all() or ray[0] <= 0:
        continue
      direction = world_from_car @ ray / np.linalg.norm(ray)
      horizontal = bool(w * frame.size[0] > h * frame.size[1])
      scale = max(w * frame.size[0], h * frame.size[1]) / frame.focal_length
      observations.append((direction, horizontal, lamp_sample(frame.image, box), scale))

    # Use a unique match in both directions. Nearby lights can govern different lanes.
    choices = [[] for _ in observations]
    references = [[] for _ in self.heads]
    for j, old in enumerate(self.heads):
      predicted = old.rays[-1][1] if old.position is None else old.position - self.origin
      predicted = predicted / max(1e-8, np.linalg.norm(predicted))
      for i, (direction, horizontal, _, scale) in enumerate(observations):
        error = np.linalg.norm(direction - predicted)
        if horizontal == old.horizontal and 0.60 < scale / old.scale < 1.75 and error < (0.045 if old.position is None else 0.012):
          choices[i].append((error, j))
          references[j].append((error, i))

    def closest(options):
      options.sort()
      if options and (len(options) == 1 or options[1][0] - options[0][0] > 0.008):
        return options[0][1]
      return None

    heads, visible = [], []
    for i, (direction, horizontal, lamp, scale) in enumerate(observations):
      j = closest(choices[i])
      old = self.heads[j] if j is not None and closest(references[j]) == i else None
      sample = (self.origin.copy(), direction, scale)
      rays = (*old.rays[-11:], sample) if old else (sample,)
      point = intersection(rays)
      if point is None and old is not None and old.position is not None:
        delta = old.position - self.origin
        if np.linalg.norm(delta / max(1e-8, np.linalg.norm(delta)) - direction) < 0.007:
          point = old.position
      if point is not None:
        forward, right, _ = world_from_car.T @ (point - self.origin)
        if 2.0 < forward < 95 and abs(right) < 28 and 2.0 <= point[2] <= 12.0:
          same_lamp = old and frame.stamp - old.seen <= 0.55 and old.lamp[0] == lamp[0] and abs(old.lamp[1] - lamp[1]) < 0.18
          color, fraction = lamp if same_lamp else ('unknown', 0.5)
          visible.append((float(forward), float(right), float(point[2]), horizontal, color, float(fraction)))
        else:
          point = None
      heads.append(Head(rays, point, horizontal, lamp, scale, frame.stamp))
    # A brief missed box can be matched again by its projected bearing. Hidden
    # tracks contribute no visible lamp and ambiguous associations are discarded.
    heads.extend(head for j, head in enumerate(self.heads) if not references[j] and head.position is not None)
    self.heads = heads[:12]
    return tuple(visible)


def visible_signals(sources, now):
  """Move each capture into the display's car frame before matching ROAD and WIDE."""
  visible = []
  try:
    for lens in ('road', 'wide'):
      if lens not in sources:
        continue
      stamp, (speed, rate), signals = sources[lens]
      age = now - stamp
      if not (0 <= age < 0.55 and 0 <= speed < 65 and abs(rate) < 1.5):
        continue
      yaw = rate * age
      c, s = math.cos(yaw), math.sin(yaw)
      travel = speed * age
      df, dr = travel * math.cos(yaw / 2), travel * math.sin(yaw / 2)
      primary = tuple(visible)
      for d, y, h, horizontal, color, fraction in signals[:12]:
        if not (type(horizontal) is bool and color in ('unknown', 'green', 'red', 'yellow') and 0 <= fraction <= 1 and 2 <= h <= 12):
          continue
        z, x = c * (d - df) + s * (y - dr), -s * (d - df) + c * (y - dr)
        if not (2 < z < 95 and abs(x) < 28):
          continue
        # A common bearing and compatible range/height identify a cross-camera
        # duplicate. Never coalesce two distinct heads seen by the same camera.
        if any(abs(z - pz) < 2 + 0.15 * z and abs(x / z - px / pz) < 0.022 and abs(h - ph) < 1.0 for pz, px, ph, *_ in primary):
          continue
        visible.append((z, x, h, horizontal, color, fraction))
  except (ValueError, TypeError, OverflowError):
    return ()
  return tuple(visible)
