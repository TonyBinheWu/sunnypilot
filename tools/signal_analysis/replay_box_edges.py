"""Track two reviewer-seeded transverse stripes in decoded images, in pixels only."""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

from tools.signal_analysis.replay_stop_boundary import MAX_GAP, finite


def stripe(gray, center, left, right, radius):
  """Require local contrast on both sides of a stripe across multiple lateral bins."""
  h, w = gray.shape
  x = np.linspace(left, right-1, 60).astype(int)
  offset = max(3, round(h*.012))
  ys = np.arange(round(center)-radius, round(center)+radius+1)
  slopes = np.linspace(-.06, .06, 9)
  y = ys[:, None, None] + np.rint(slopes[:, None]*(x-w/2)).astype(int)
  if y.min() < offset or y.max() >= h-offset:
    return None
  contrast = gray[y, x] - np.maximum(gray[y-offset, x], gray[y+offset, x])
  support = np.median(contrast.reshape(len(ys), len(slopes), 6, 10), axis=-1)
  scores = np.where((support >= 3).sum(axis=2) >= 5, np.median(support, axis=2), 0.).max(axis=1)
  best = int(np.argmax(scores))
  if scores[best] < 4 or np.any((abs(ys-ys[best]) >= offset) & (scores >= .8*scores[best])):
    return None
  return int(ys[best])


def follow(frames, *, far_y, near_y, left, right):
  """Yield both rows only while both tracks survive. Loss requires new manual seeds."""
  last = size = None
  locked = True
  for frame, eof, image in frames:
    h, w = image.shape[:2]
    if size is None:
      if not (0 <= left < w/2 < right <= w and right-left >= .12*w and h/2 < far_y < near_y < h):
        raise ValueError('invalid reviewed region')
      radius = max(3, round(h*.016))
      if near_y-far_y <= 2*radius:
        raise ValueError('overlapping search regions')
      size = (w, h)
    if not (type(frame) is int and frame >= 0 and finite(eof) and eof >= 0 and size == (w, h)
            and (last is None or (frame == last[0]+1 and 0 < eof-last[1] <= MAX_GAP))):
      locked = False
    if locked:
      gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
      far = stripe(gray, far_y, left, right, radius)
      near = stripe(gray, near_y, left, right, radius)
      if (near is None or far is None or near-far <= 2*radius or near < near_y-2 or far < far_y-2):
        locked = False
      else:
        near_y, far_y = near, far
    last = (frame, eof)
    yield dict(frame=frame, eof=eof, near_y=near_y if locked else None, far_y=far_y if locked else None)


def video_frames(video, timestamps, start):
  capture = cv2.VideoCapture(str(video))
  try:
    for i, row in enumerate(timestamps):
      ok, image = capture.read()
      if not ok or row['index'] != i:
        raise ValueError('timeline does not match video')
      if i >= start:
        yield row['frame'], row['eof'], image
    if capture.read()[0]:
      raise ValueError('missing exposure timestamps')
  finally:
    capture.release()


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('video', type=Path)
  parser.add_argument('timeline', type=Path)
  parser.add_argument('--start', type=int, required=True)
  parser.add_argument('--rows', nargs=2, type=int, required=True, metavar=('FAR', 'NEAR'))
  parser.add_argument('--columns', nargs=2, type=int, required=True, metavar=('LEFT', 'RIGHT'))
  args = parser.parse_args()
  records = json.loads(args.timeline.read_text(encoding='utf-8'))
  if not 0 <= args.start < len(records):
    parser.error('invalid starting exposure')
  stream = video_frames(args.video, records, args.start)
  for result in follow(stream, far_y=args.rows[0], near_y=args.rows[1], left=args.columns[0], right=args.columns[1]):
    print(json.dumps(result, allow_nan=False))
