"""Marks the moments of a drive at which the car's own camera, the radars and our detector disagree, as they are the ones to learn from.

Only an entry in the log of the drive. Nothing is sent, and nobody says who was right: that is for whoever labels the pictures.
Read them with tools/model_training/list_label_moments.py.
"""
from math import hypot, isfinite

from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA

EVERY = .5                 # s
LASTS, FORGET = 1.5, 5.    # s that they have to disagree in all pictures, our detector needs one to two for each. s without a picture
QUIET = 20.                # s until the same kind is marked again
AHEAD, ASIDE = (6., 35.), 6.  # m that our detector is good for
SAME = 3., 1.6             # m along and across: one object
RIDERS = ('motorcycle', 'bicycle', 'person')
SCOOTER, PERSON, LARGE = 3, 5, 1  # what the car's camera calls them
FLIPS, WITHIN = 3, 4.      # changes of one line between solid and dashed, s


def near(d, y, rows):
  return [kind for kind, a, b in rows if abs(a - d) < SAME[0] and abs(b - y) < SAME[1]]


def disagreements(objects, points):
  """objects: (kind, forward from the bumper, right) of our detector, points: radar points. {what: (forward, right)}, the nearest of each."""
  found = {}

  def add(what, d, y):
    if what not in found or hypot(d, y) < hypot(*found[what]):
      found[what] = round(d, 1), round(y, 1)
  told = []
  for p in points:
    d, y, kind = p.dRel, -p.yRel, int(p.objectKind)
    if str(p.radarSource) != 'corner180' or not p.measured or not isfinite(d) or not isfinite(y):
      continue
    told.append((kind, d, y))
    if not (AHEAD[0] < d < AHEAD[1] and abs(y) < ASIDE):
      continue
    ours = near(d, y, objects)
    if kind == SCOOTER and not any(k in RIDERS for k in ours):
      add('scooter_as_other' if ours else 'scooter_missed', d, y)
    elif kind in (PERSON, LARGE):  # nobody has confirmed these two yet
      add('person_told' if kind == PERSON else 'large_told', d, y)
  for kind, d, y in objects:
    if kind in RIDERS[:2] and AHEAD[0] < d < AHEAD[1] and abs(y) < ASIDE and near(d, y, told) == [2]:
      add('scooter_told_as_car', d, y)
  return found


class LabelMoments:
  def __init__(self, send):
    self.send, self.next = send, 0.
    self.since, self.quiet, self.flips, self.line = {}, {}, ([], []), [None, None]

  def _mark(self, what, now, **more):
    if now >= self.quiet.get(what, 0.):
      self.quiet[what] = now + QUIET
      self.send({'what': what, **more})

  def lines(self, codes, now):
    for i, code in enumerate(codes):
      kind = {0: 'dashed', 5: 'dashed', 1: 'solid', 4: 'solid'}.get(int(code) % 10) if code else None
      if kind is None:
        continue
      if self.line[i] not in (None, kind):
        self.flips[i].append(now)
      self.line[i] = kind
      self.flips[i][:] = [t for t in self.flips[i] if 0 <= now - t < WITHIN]
      if len(self.flips[i]) >= FLIPS:
        self._mark('line_unsure', now, side=('left', 'right')[i])

  def update(self, now, objects, points, speed):
    """objects: None while our detector has no fresh picture."""
    if objects is None:
      return
    found = disagreements(objects, points)
    self.since = {what: (since if (since := self.since.get(what, (now, now)))[1] > now - FORGET else (now, now))[:1] + (now,) for what in found}
    for what, (d, y) in found.items():
      if now - self.since[what][0] >= LASTS:
        self._mark(what, now, ahead=d, right=y, speed=round(speed, 1))


def sample(sm, now, read_scene):
  """Arguments of update(), None without a valid car or while it stands."""
  if not (sm.valid['carState'] and sm.alive['carState']) or not sm['carState'].canValid or sm['carState'].vEgo < 1.:
    return None
  if not sm.alive['liveTracks'] or sm['liveTracks'].errors.canError:
    return None
  scene = read_scene(now, with_stamp=True)
  objects = [(row[0], row[1] - RADAR_TO_CAMERA, row[2]) for row in scene[0]] if scene[-1] is not None else None
  return objects, sm['liveTracks'].points, sm['carState'].vEgo
