"""Whether the bus ahead on the right signals to the left, which it does before it leaves its stop.

The objects are only looked for about once a second on a small device, a lamp flashes faster than that. So the one place where the bus was seen is looked
at ten times a second in between, which costs little. The sign with the running text above the rear window is amber as well and left out.
Only a bus that stands beside our lane counts: pictures of one that we pass or that drives are full of changes that look like a lamp.
"""
import json
import math

import numpy as np

ROWS, COLUMNS = 18, 16    # of the picture of the bus
TOP = .34                 # part of its height that is left out, where signs are
MARGIN = .10              # of its width on both sides, the box is not exact
EVERY = .1                # s between two looks
MEMORY = 3.2              # s
ENOUGH = 1.7              # s of looks for an answer
BRIGHT, DARK = .07, .3    # part of a field that is amber while the lamp is lit, and part of that which is left while it is not
PHASE = .15, .75          # s that it is lit and dark, about 90 times a minute
EVEN = .09                # s
CHANGES = 4               # lit and dark that are seen in the time
RIGHT_LAMP = .62          # of the width: on a bus ahead on the right its rear is the right part of the picture, its left side the left one


def lamps(bgr):
  """Part of every field that shines amber. bgr: picture of the bus with its margins."""
  import cv2
  height, width = bgr.shape[:2]
  hsv = cv2.cvtColor(bgr[int(TOP * height):], cv2.COLOR_BGR2HSV)
  lit = cv2.inRange(hsv, (7, 120, 200), (28, 255, 255))
  fields = cv2.resize(lit, (COLUMNS, ROWS), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
  return cv2.dilate(fields, np.ones((3, 3), np.uint8))  # the picture of the bus moves a little within its box


def flashes(stamps, values):
  """Whether one field is lit and dark in turns as a lamp is."""
  high, low = np.percentile(values, 88), np.percentile(values, 12)
  if high < BRIGHT or low > DARK * high:
    return False
  lit = values > (high + low) / 2
  edges = np.flatnonzero(np.diff(lit)) + 1
  if len(edges) < CHANGES:
    return False
  times = np.diff(stamps[edges])
  steady = (times >= PHASE[0] - 1e-6) & (times <= PHASE[1] + 1e-6)
  # Lit and dark take about as long every time, a reflection that wanders does not
  return bool(steady.all()) and len(times) >= CHANGES - 1 and max(times[i::2].std() for i in (0, 1)) <= EVEN


class BusSignal:
  def __init__(self):
    self.looks = []

  def reset(self):
    self.looks = []

  def add(self, now, bgr):
    """Returns 'left', 'right', 'both' or ''."""
    self.looks = [look for look in self.looks if 0 < now - look[0] <= MEMORY]
    self.looks.append((now, lamps(bgr)))
    return self.answer()

  def answer(self):
    if len(self.looks) < 12 or self.looks[-1][0] - self.looks[0][0] < ENOUGH:
      return ''
    stamps, values = np.array([look[0] for look in self.looks]), np.array([look[1] for look in self.looks])
    moving = np.argwhere(values.max(axis=0) - values.min(axis=0) >= .7 * BRIGHT)
    found = [(x + .5) / COLUMNS for y, x in moving if flashes(stamps, values[:, y, x])]
    if not found:
      return ''
    left, right = min(found) < RIGHT_LAMP - .1, max(found) > RIGHT_LAMP + .1
    return 'both' if left and right else 'right' if right else 'left'


# ---- the bus and our speed
ASIDE, NEAR, FAR = (1.8, 6.), 6., 62.  # m to the right and ahead of the camera
SAME = 9.                 # m that the place of one bus differs from look to look
STANDS, TRUST = 1.5, .9  # m/s, and s that it is known for
LOOKS = 5.                # s of places that tell how fast it is
GONE = 2.5                # s without the bus
SHOWN = 1.5               # s that the signal counts after it was last read, it is hidden now and then
FASTEST = 62 / 3.6        # m/s, there are no stops on faster roads
KEEPS = 10.               # m from the camera to the bus where we would stand, nearer than about 7 it is not in the picture any more
REACTS = .4               # s until the car slows down as it is asked to
BRAKE, MOST = 1., 2.     # m/s² that it is planned with, and above which we rather go on
PATIENCE = 8.             # s, then we pass it
BUS = 26.                 # m along the road in which it is not done for the same one again


def boxes(detections, project):
  """[[x, y, w, h, m ahead, m to the right]] of the buses that are seen whole. project: of a box, None without its place."""
  rows = []
  for kind, box in detections:
    x, y, w, h = box
    if kind == 'bus' and x > .01 and x + w < .985 and (place := project(box)) is not None:
      rows.append([*(round(float(v), 4) for v in box), *(round(float(v), 2) for v in place)])
  return rows[:4]


def read(now, path):
  """(stamp, rows) of boxes(), (None, ()) without any."""
  try:
    with path.open('rb') as f:
      packet = json.loads(f.read(32768))
    stamp, rows = packet['buses']
    if 0 <= now - stamp < 1.5 and all(len(row) == 6 and all(map(math.isfinite, row)) for row in rows):
      return stamp, rows
  except (OSError, ValueError, KeyError, TypeError):
    pass
  return None, ()


class Buses:
  def __init__(self):
    self.signal, self.places, self.box, self.stamp = BusSignal(), [], None, None
    self.told = self.waiting = None  # s when it was read last, and since when we wait
    self.passed = []                 # where we have gone on
    self.answer = ''

  def _forget(self):
    self.signal.reset()
    self.places, self.box, self.told, self.waiting, self.answer = [], None, None, None, ''

  def see(self, stamp, rows, driven):
    """A new look of the detector. driven: m that our car had driven at that time."""
    if stamp is None or stamp == self.stamp:
      return
    self.stamp = stamp
    rows = [row for row in rows if ASIDE[0] < row[5] < ASIDE[1] and NEAR < row[4] < FAR]
    if not rows:
      return
    last = self.places[-1][1] if self.places else None
    row = min(rows, key=lambda row: row[4] if last is None else abs(driven + row[4] - last))
    if last is not None and abs(driven + row[4] - last) > SAME:
      self._forget()
    self.places = [place for place in self.places if stamp - place[0] < LOOKS] + [(stamp, driven + row[4])]
    self.box = row[:5], driven

  @property
  def speed(self):
    """m/s of the bus or None."""
    if len(self.places) < 2 or self.places[-1][0] - self.places[0][0] < TRUST:
      return None
    stamps, places = np.array(self.places).T
    return float(np.polyfit(stamps - stamps[0], places, 1)[0])

  def where(self, driven):
    """Its box now with the margins, (x0, y0, x1, y1) as parts of the picture. It stands, so what was seen grows from the middle as we come closer."""
    if self.box is None:
      return None
    (x, y, w, h, d), then = self.box
    left = d - (driven - then)
    if left < NEAR:
      return None
    k = d / left
    x0, x1, y0, y1 = (.5 + (v - .5) * k for v in (x - MARGIN * w, x + (1 + MARGIN) * w, y, y + h))
    return (x0, max(0., y0), min(1., x1), min(1., y1)) if 0 <= x0 < .97 and y1 > .1 and x1 < 1.04 else None

  def update(self, now, speed, driven, gas, picture):
    """m/s or None. picture: of a place as where() gives it, None without a new one."""
    self.passed = [place for place in self.passed if place > driven - BUS]
    if not self.places or now - self.places[-1][0] > GONE or speed > FASTEST:
      if self.places:
        self._forget()
      return None
    its = self.speed
    if its is not None and its >= STANDS:
      self.signal.reset()
    elif (place := self.where(driven)) is not None and (bgr := picture(place)) is not None:
      self.answer = self.signal.add(now, bgr)
      if self.answer == 'left' and its is not None:
        self.told = now
    at = self.places[-1][1]
    left = at - driven - KEEPS
    if self.told is None or now - self.told > SHOWN or gas or left < -4. or any(abs(at - place) < BUS for place in self.passed):
      if gas and self.waiting is not None:
        self.passed.append(at)
      self.waiting = None
      return None
    if self.waiting is None:
      if speed ** 2 / (2 * max(.1, left)) > MOST:
        self.passed.append(at)  # too late to do it gently
        return None
      self.waiting = now
    if now - self.waiting > PATIENCE + speed:
      self.passed.append(at)
      self.waiting = None
      return None
    brake = max(BRAKE, min(MOST, speed ** 2 / (2 * max(.1, left))))
    left -= REACTS * speed
    return min(math.sqrt(2 * brake * left), .25 + .7 * left) if left > .15 else 0.


class Eye:
  """Small pictures of the road camera, from when a bus is there for the first time."""
  def __init__(self):
    self.client = None
    self.frame = -1

  def __call__(self, place):
    try:
      return self._look(place)
    except (ImportError, RuntimeError, ValueError, OSError):
      return None  # the other rules go on without it

  def _look(self, place):
    from msgq.visionipc import VisionIpcClient, VisionStreamType
    from openpilot.selfdrive.ui.onroad.scene_objects import resized_bgr
    if self.client is None:
      self.client = VisionIpcClient('camerad', VisionStreamType.VISION_STREAM_ROAD, True)
    if not self.client.is_connected() and not self.client.connect(False):
      return None
    buf = self.client.recv(timeout_ms=8)
    if buf is None or self.client.frame_id == self.frame:
      return None
    self.frame = self.client.frame_id
    x0, x1 = (int(v * buf.width) // 2 * 2 for v in place[::2])
    y0, y1 = (int(v * buf.height) // 2 * 2 for v in place[1::2])
    if min(x1 - x0, y1 - y0) < 24:
      return None
    return resized_bgr(buf, 160, 160, (x0, y0, x1, y1))
