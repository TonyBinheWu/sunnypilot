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
    counts = [0] * len(items)
    if prev is not None:
      prior, frame, eof, old, streaks = prev
      if prior == key and frame < row['frame'] and 0 < row['eof'] - eof <= 650_000_000:
        links = [[j for j, (label, b) in enumerate(old) if label == kind and overlaps(a, b)] for kind, a in items]
        for i, matches in enumerate(links):
          if len(matches) != 1 or sum(matches[0] in group for group in links) != 1:
            continue
          j = matches[0]
          w, h = items[i][1][2:]
          r, s = old[j][1][2:]
          if 1.06 <= w/r <= 1.6 and 1.06 <= h/s <= 1.6 and .85 <= (w/r)/(h/s) <= 1.18:
            counts[i] = streaks[j] + 1
    self.previous = key, row['frame'], row['eof'], items, counts
    return sorted({kind for (kind, _), n in zip(items, counts, strict=True) if n >= 2})
