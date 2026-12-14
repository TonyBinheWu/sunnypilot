"""Image expansion for shadow comparisons only. No depth, TTC or control authority."""
import math

KINDS = ('person', 'motorcycle', 'bicycle', 'car', 'truck', 'bus')


def candidates(boxes):
  valid = []
  for kind, box in boxes:
    if kind not in KINDS or len(box) != 4 or not all(map(math.isfinite, box)):
      continue
    x, y, w, h = map(float, box)
    if min(x, y) > .01 and min(w, h) >= .04 and max(x+w, y+h) < .99:
      valid.append((kind, (x, y, w, h)))
  return valid if len(valid) <= 24 else []


def overlaps(a, b):
  x, y, w, h = a
  u, v, r, s = b
  common = max(0., min(x+w, u+r)-max(x, u)) * max(0., min(y+h, v+s)-max(y, v))
  return common >= .3 * (w*h + r*s - common)


class Expansion:
  def __init__(self):
    self.previous = None

  def observe(self, row):
    prev, self.previous = self.previous, None
    items = row['candidates']
    calib = tuple(row['calibration'])
    if not items or not calib or not all(map(math.isfinite, calib)):
      return []
    key = row['lens'], calib
    trends = [None] * len(items)
    if prev is not None:
      prior, frame, eof, old, history = prev
      if prior == key and frame < row['frame'] and 100_000_000 <= row['eof'] - eof <= 650_000_000:
        dt = (row['eof'] - eof) * 1e-9
        links = [[j for j, (label, b) in enumerate(old) if label == kind and overlaps(a, b)] for kind, a in items]
        for i, matches in enumerate(links):
          if len(matches) != 1 or sum(matches[0] in group for group in links) != 1:
            continue
          j = matches[0]
          x, y, w, h = items[i][1]
          u, v, r, s = old[j][1]
          # Scale thresholds with camera time. Reject changes in pose, strong
          # lateral reversals and single-frame size jumps followed by jitter.
          dw, dh = math.log(w/r), math.log(h/s)
          if not (max(.025, .11*dt) <= min(dw, dh) and max(dw, dh) <= min(.47, 1.2*dt)
                  and abs(dw-dh) < .14):
            continue
          rate = (dw+dh) / (2*dt)
          dx = (x+w/2-u-r/2) / r
          dy = (y+h/2-v-s/2) / s
          confirmed = False
          if history[j] is not None:
            last_rate, last_dx, last_dy, last_growth, _ = history[j]
            confirmed = (.4 <= rate/last_rate <= 2.5 and dx*last_dx >= -.02 and dy*last_dy >= -.02
                         and last_growth + min(dw, dh) >= .095)
          trends[i] = rate, dx, dy, min(dw, dh), confirmed
    self.previous = key, row['frame'], row['eof'], items, trends
    return sorted({kind for (kind, _), trend in zip(items, trends, strict=True) if trend and trend[-1]})
