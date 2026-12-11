"""Locate stationary, elevated signal heads from calibrated camera rays and measured ego motion."""

from dataclasses import dataclass
import math
from typing import NamedTuple

import numpy as np


def red_halo(hue, sat, val):
  """A clipped red LED may have a white or amber core after chroma subsampling."""
  import cv2

  h, w = val.shape
  if not 1.4 <= w / h <= 4.5 or h < 7:
    return None
  # Only resolve the first lamp of a horizontal housing. A second lit
  # aperture or a bright background is ambiguous, even with a red fringe.
  rest = val[:, w // 2:]
  if np.mean(rest < 115) < .55 or np.count_nonzero(rest >= 200) >= 3:
    return None
  count, labels, stats, centers = cv2.connectedComponentsWithStats((val >= 205).astype(np.uint8))
  cores = [k for k in range(1, count) if stats[k, 4] >= max(4, .025 * h * h)]
  if len(cores) != 1:
    return None
  k = cores[0]
  clipped = (sat < 65) | ((hue >= 9) & (hue <= 34))
  if np.count_nonzero((labels == k) & clipped) < 3:
    return None
  u, v = centers[k] + .5
  _, _, cw, ch, area = stats[k]
  if not (.07 < u / w < .31 and .2 < v / h < .8 and .5 <= cw / ch <= 2 and area >= .45 * cw * ch):
    return None
  if np.count_nonzero((hue >= 42) & (hue <= 95) & (sat > 95) & (val >= 105)) >= 3:
    return None
  yy, xx = np.nonzero(((hue <= 8) | (hue >= 170)) & (sat >= 65) & (val > 105))
  dx, dy = xx + .5 - u, yy + .5 - v
  radius = max(cw, ch)
  ring = (dx**2 + dy**2 <= (.95 * radius)**2) & (dx**2 + dy**2 >= (.28 * radius)**2)
  if np.count_nonzero(ring) >= max(6, .22 * area) and np.ptp(dx[ring]) >= .5 * cw and np.ptp(dy[ring]) >= .5 * ch:
    return float(u / w)
  return None


def lamp_sample(image, box, *, margin=0):
  """Return the visible lamp colour and its position along the housing, or unknown."""
  import cv2

  x, y, w, h = box
  ih, iw = image.shape[:2]
  x0, x1 = round(x * iw), round((x + w) * iw)
  y0, y1 = round(y * ih), round((y + h) * ih)
  if min(x1 - x0, y1 - y0) < 5:
    return 'unknown', 0.5
  left_edge, top_edge = max(0, x0 - margin), max(0, y0 - margin)
  crop = image[top_edge : min(ih, y1 + margin), left_edge : min(iw, x1 + margin)]
  if min(crop.shape[:2]) < 5:
    return 'unknown', 0.5
  hue, sat, val = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
  if np.mean(val < 115) < 0.20:
    return 'unknown', 0.5
  if not margin:
    red = red_halo(hue, sat, val)
    if red is not None:
      return 'red', red
  lit = (sat > 95) & (val >= max(105, float(np.median(val)) + 32))
  lamps = []
  for color, hues in (('red', (hue <= 8) | (hue >= 170)), ('yellow', (hue >= 16) & (hue <= 34)), ('green', (hue >= 42) & (hue <= 95))):
    count, _, stats, centers = cv2.connectedComponentsWithStats((lit & hues).astype(np.uint8))
    for k in range(1, count):
      left, top, width, height, area = stats[k]
      u, v = centers[k] + (0.5 + left_edge, 0.5 + top_edge)
      overlap_w = max(0, min(x1, left_edge + left + width) - max(x0, left_edge + left))
      overlap_h = max(0, min(y1, top_edge + top + height) - max(y0, top_edge + top))
      if (
        2 <= min(width, height)
        and max(width, height) <= 2.6 * min(width, height)
        and max(3, 0.01 * val.size) <= area <= 0.32 * val.size
        and area >= 0.4 * width * height
        and left > 0
        and top > 0
        and left + width < val.shape[1]
        and top + height < val.shape[0]
        and x0 <= u < x1
        and y0 <= v < y1
        and overlap_w * overlap_h >= 0.7 * width * height
      ):
        lamps.append((color, (u - x0) / (x1 - x0) if x1 - x0 > y1 - y0 else (v - y0) / (y1 - y0)))
  return lamps[0] if len(lamps) == 1 else ('unknown', 0.5)


@dataclass
class Head:
  rays: tuple
  position: np.ndarray | None
  horizontal: bool
  lamp: tuple
  scale: float
  seen: float


class SignalDirection(NamedTuple):
  reference: str
  x: float
  y: float
  horizontal: bool
  color: str
  fraction: float


def signal_motion(frame):
  return (0.0, 0.0) if getattr(frame, 'standstill', False) else frame.ego


def refreshed_boxes(previous, image, boxes):
  """Re-observe a recent YOLO housing in a newer exposure from the same lens."""
  import cv2
  if previous.shape != image.shape:
    return []
  height, width = image.shape[:2]
  result = []
  for x, y, w, h in boxes[:12]:
    left, top, right, bottom = (round(x*width), round(y*height), round((x+w)*width), round((y+h)*height))
    sw, sh = right-left, bottom-top
    if min(sw, sh) < 4 or not (0 <= left < right <= width and 0 <= top < bottom <= height):
      continue
    radius = min(36, max(12, sw, sh))
    x0, y0 = max(0, left-radius), max(0, top-radius)
    template = cv2.cvtColor(previous[top:bottom, left:right], cv2.COLOR_BGR2GRAY)
    if template.std() < 12:
      continue
    patch = image[y0:min(height, bottom+radius), x0:min(width, right+radius)]
    scores = cv2.matchTemplate(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (u, v) = cv2.minMaxLoc(scores)
    if score < .85:
      continue
    scores[max(0,v-sh//2):v+sh//2+1, max(0,u-sw//2):u+sw//2+1] = -1
    if scores.max() > score-.08:
      continue
    result.append(((x0+u)/width, (y0+v)/height, sw/width, sh/height))
  return result


def signal_housings(image, boxes):
  """A detector can box both a lit bulb and its housing. Join overlapping pairs only."""

  def sample(box):
    lamp = lamp_sample(image, box)
    # Tight detector boxes can cut through the lit disc. Inspect its immediate
    # surround; the centre and most of the component must still lie in the box.
    return lamp if lamp[0] != 'unknown' else lamp_sample(image, box, margin=2)

  bounds = [(x, y, x + w, y + h) for x, y, w, h in boxes]
  partners = [[] for _ in bounds]
  for i, (x1, y1, x2, y2) in enumerate(bounds):
    for j in range(i):
      a, b, c, d = bounds[j]
      overlap = max(0.0, min(x2, c) - max(x1, a)) * max(0.0, min(y2, d) - max(y1, b))
      if overlap > 0.60 * min((x2 - x1) * (y2 - y1), (c - a) * (d - b)):
        partners[i].append(j)
        partners[j].append(i)
  for i, box in enumerate(boxes):
    if len(partners[i]) != 1 or len(partners[partners[i][0]]) != 1:
      yield box, sample(box)
      continue
    j = partners[i][0]
    if j < i:
      continue
    a, b, c, d = bounds[j]
    x1, y1, x2, y2 = bounds[i]
    x, y = min(x1, a), min(y1, b)
    w, h = max(x2, c) - x, max(y2, d) - y
    merged = (x, y, w, h)
    lamp = sample(merged)
    # A full housing can have too little contrast, even when the smaller bulb
    # crop is clear. Express that sample in the housing's long-axis coordinates.
    ih, iw = image.shape[:2]
    votes = [] if lamp[0] == 'unknown' else [lamp]
    for ox, oy, ow, oh in (box, boxes[j]):
      color, frac = sample((ox, oy, ow, oh))
      if color != 'unknown':
        along_x = ow * iw > oh * ih
        u, v = ox + ow * (frac if along_x else 0.5), oy + oh * (0.5 if along_x else frac)
        pos = (u - x) / w if w * iw > h * ih else (v - y) / h
        # A nested crop can see only the amber core of the same red LED.
        if lamp[0] == 'red' and color == 'yellow' and abs(pos - lamp[1]) < .10 and ow * oh < .55 * w * h:
          continue
        votes.append((color, pos))
    if votes and all(color == votes[0][0] and abs(pos - votes[0][1]) < 0.25 for color, pos in votes):
      yield merged, votes[0]
    else:
      yield merged, ('unknown', 0.5)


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
    stopped = getattr(frame, 'standstill', False)
    calibrated = frame.inverse is not None and bool(frame.calibration) and frame.focal_length > 0
    ego = signal_motion(frame)
    if (not calibrated and not stopped) or ego is None or not (0 <= ego[0] < 65 and abs(ego[1]) < 1.5):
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
    self.origin[2] = frame.calibration[-1] if calibrated else 0.0
    self.ego, self.stamp = ego, frame.stamp
    self.heads = [head for head in self.heads if frame.stamp - head.seen <= 0.85]
    c, s = math.cos(self.yaw), math.sin(self.yaw)
    world_from_car = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, -1.0]])  # camera down -> world up
    observations = []
    valid_boxes = [box for box in boxes[:12] if 0 < box[0] < box[0] + box[2] < 1 and 0 < box[1] < box[1] + box[3] < 1]
    for box, sampled in signal_housings(frame.image, valid_boxes):
      x, y, w, h = box
      u, v = (x + w / 2) * frame.size[0], (y + h / 2) * frame.size[1]
      if calibrated and frame.name == 'wide' and math.hypot(u - frame.size[0] / 2, v - frame.size[1] / 2) > 0.6 * frame.focal_length:
        continue
      # Without calibration, these image coordinates are used only to associate
      # consecutive boxes from this lens. They cannot seed a metric position.
      ray = frame.inverse @ [u, v, 1.0] if calibrated else np.array((1.0, x + w / 2 - 0.5, y + h / 2 - 0.5))
      if not np.isfinite(ray).all() or ray[0] <= 0:
        continue
      direction = world_from_car @ ray / np.linalg.norm(ray)
      horizontal = bool(w * frame.size[0] > h * frame.size[1])
      scale = max(w * frame.size[0], h * frame.size[1]) / frame.focal_length if calibrated else max(w, h)
      observations.append((direction, horizontal, sampled, scale))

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
      point = intersection(rays) if calibrated else None
      if point is None and calibrated and old is not None and old.position is not None:
        delta = old.position - self.origin
        if np.linalg.norm(delta / max(1e-8, np.linalg.norm(delta)) - direction) < 0.007:
          point = old.position
      same_lamp = old and frame.stamp - old.seen <= 0.55 and old.lamp[0] == lamp[0] and abs(old.lamp[1] - lamp[1]) < 0.18
      color, fraction = lamp if same_lamp else ('unknown', 0.5)
      if point is not None:
        forward, right, _ = world_from_car.T @ (point - self.origin)
        if 2.0 < forward < 95 and abs(right) < 28 and 2.0 <= point[2] <= 12.0:
          visible.append((float(forward), float(right), float(point[2]), horizontal, color, float(fraction)))
        else:
          point = None
      if point is None:
        forward, right, down = world_from_car.T @ direction
        if calibrated:
          visible.append(('bearing', float(right / forward), float(-down / forward), horizontal, color, float(fraction), self.origin[2]))
        else:
          visible.append(('image', float(0.5 + right / forward), float(0.5 + down / forward), horizontal, color, float(fraction), None))
      heads.append(Head(rays, point, horizontal, lamp, scale, frame.stamp))
    # A brief missed box can be matched again by its projected bearing. Hidden
    # tracks contribute no visible lamp and ambiguous associations are discarded.
    heads.extend(head for j, head in enumerate(self.heads) if not references[j] and head.position is not None)
    self.heads = heads[:12]
    return tuple(visible)


def visible_signals(sources, now):
  """Move each capture into the display's car frame before matching ROAD and WIDE."""
  visible = []
  positioned_lenses = []
  directions = []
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
      for row in signals[:12]:
        d, y, h, horizontal, color, fraction, *extra = row
        if not (type(horizontal) is bool and color in ('unknown', 'green', 'red', 'yellow') and 0 <= fraction <= 1):
          continue
        if d in ('image', 'bearing'):
          if len(extra) != 1:
            continue
          if d == 'image':
            if speed != 0 or rate != 0 or not (0 < y < 1 and 0 < h < 1):
              continue
          else:
            if not (abs(y) < 4 and abs(h) < 4 and isinstance(extra[0], (float, int)) and 0.5 <= extra[0] <= 3):
              continue
            # A ray can be rotated into the current view, but translation
            # requires depth. Bound its age and travel until depth is known.
            forward = c + s * y
            if forward <= 0 or ((speed or rate) and (age > 0.35 or travel > 4.0)):
              continue
            y, h = (c * y - s) / forward, h / forward
          directions.append((lens, SignalDirection(d, y, h, horizontal, color, fraction), extra[0]))
          continue
        if extra or not 2 <= h <= 12:
          continue
        z, x = c * (d - df) + s * (y - dr), -s * (d - df) + c * (y - dr)
        if not (2 < z < 95 and abs(x) < 28):
          continue
        # A common bearing and compatible range/height identify a cross-camera
        # duplicate. Never coalesce two distinct heads seen by the same camera.
        if any(abs(z - pz) < 2 + 0.15 * z and abs(x / z - px / pz) < 0.022 and abs(h - ph) < 1.0 for pz, px, ph, *_ in primary):
          continue
        visible.append((z, x, h, horizontal, color, fraction))
        positioned_lenses.append(lens)
  except (ValueError, TypeError, OverflowError):
    return ()
  confirmed = list(zip(positioned_lenses, visible, strict=True))
  selected = []
  # Image coordinates cannot be compared across uncalibrated lenses. Prefer a
  # single lens for that fallback. Calibrated bearings can be matched directly.
  bearings = [entry for entry in directions if entry[1].reference == 'bearing']
  if visible or bearings:
    for lens, marker, height in bearings:
      if any(other != lens and abs(marker.x - x / z) < 0.025 and abs(marker.y - (up - height) / z) < 0.025 for other, (z, x, up, *_) in confirmed):
        continue
      if any(other != lens and abs(marker.x - old.x) < 0.025 and abs(marker.y - old.y) < 0.025 for other, old in selected):
        continue
      selected.append((lens, marker))
  elif directions:
    selected = [(lens, marker) for lens, marker, _ in directions if lens == directions[0][0]]
  return (*visible, *(marker for _, marker in selected))
