"""Records, and only records, when the car could let others pass. Nothing here is sent to the planner, the car or a screen.

keep_clear: traffic ahead stands and we would come to stand on a junction, where stopping before it keeps the way free.
let_pass: we stand or just move off while somebody crosses our way ahead.

Each case is written once it is over, with what the car really did, to the rlog and to a short list on the device
(/api/courtesy). No positions are kept in the list. Whether the car may ever act on this is decided from these records.
"""
import json
import math
import os
from pathlib import Path
import time

import numpy as np

from opendbc.car.moving_contacts import turn_rate
from openpilot.selfdrive.navigation.scene_world import half_width
from openpilot.selfdrive.ui.onroad.scene_steady import SteadyActors, Steady

FILE = Path(os.environ.get('CARROT_DATA_DIR', '/data/carrot')) / 'state/courtesy.jsonl'
KEEP = 300                 # cases
REACH = 120.0              # m of road that junctions are looked for
TOUCH = 1.5                # m, roads that meet share a corner
ANGLE = math.radians(35)   # less is the same road or a lane beside it
TOGETHER = 6.0             # m between two crossings that are one junction
FRONT, LENGTH = 1.5, 4.7   # m from the device to the front bumper, of our car
GAP = 5.0                  # m left to a standing lead
COMFORT, HARD = 1.5, 2.5   # m/s²
SLOW = 15.0                # m/s, faster there is nothing to look for
OVER = 1.5                 # s without the reason after which a case is over
LONGEST = 120.0            # s
PLACE_AGE = 4.0            # s, junctions are looked up once a second while the position is known
SERVICES = ('radarState', 'modelV2', 'liveTracks', 'carControl')


def junctions(pieces, path, used=()):
  """[from, to] in metres along the path where other roads meet it at an angle, on the ground as drawn."""
  if path is None or len(path) < 2 or not len(pieces.a):
    return []
  start, d = path[:-1], np.diff(path, axis=0)
  length = np.hypot(*d.T)
  along = np.concatenate(([0.], np.cumsum(length)[:-1]))
  keep = (along < REACH) & (length > .01)
  start, d, length, along = start[keep], d[keep], length[keep], along[keep]
  if not len(start):
    return []
  heading, found = np.arctan2(d[:, 1], d[:, 0]), []
  for number, (row, kind, link, first) in enumerate(pieces.ways):
    if number in used or kind == 'service' or link or not (width := half_width(kind, link, False)):
      continue
    # Each corner of the other road to each piece of ours
    t = np.clip(((row[:, None] - start) * d).sum(axis=2) / length ** 2, 0, 1)
    beside = np.hypot(*np.moveaxis(row[:, None] - (start + t[..., None] * d), 2, 0))
    for corner, piece in zip(*np.nonzero(beside < TOUCH), strict=True):
      turns = [abs(math.sin(pieces.heading[first + i] - heading[piece])) for i in (corner - 1, corner) if 0 <= i < len(row) - 1]
      if turns and max(turns) > math.sin(ANGLE):
        at, half = float(along[piece] + t[corner, piece] * length[piece]), width / max(max(turns), .5)
        found.append([at - half, at + half])
  result = []
  for low, high in sorted(found):
    if result and low - result[-1][1] < TOGETHER:
      result[-1][1] = max(result[-1][1], high)
    else:
      result.append([low, high])
  return [[round(a, 1), round(b, 1)] for a, b in result if b > 0 and a < REACH]


def keep_clear(junction, speed, lead):
  """What stopping behind the lead means for a junction (from, to), both in metres from our front bumper. None without a conflict."""
  a, b = junction
  distance, pace = lead
  if a <= 0 or pace > 2.5:
    return None
  stand = distance + max(0., pace) ** 2 / (2 * COMFORT) - GAP
  if not (stand > a + .5 and stand - LENGTH < b):
    return None
  need = speed ** 2 / (2 * max(.1, a - 1.))
  return {'need': round(need, 2), 'possible': need < HARD, 'stand': round(stand, 1)}


class Crossing:
  """Who crosses our way ahead, from the camera's vehicles and from single radar targets."""
  def __init__(self):
    self.camera, self.radar, self.last, self.scene = SteadyActors(), {}, None, ()

  def update(self, now, objects, targets, speed, turn, path):
    """objects: (kind, forward, right, heading), targets: (key, forward, right, speed), from the front bumper."""
    dt = 0. if self.last is None else now - self.last
    if not 0 <= dt < 1.:
      self.camera.reset()
      self.radar, dt = {}, 0.
    self.last = now
    self.camera.update(objects, now, speed, turn, path)
    found = [('camera', o) for o in self.camera.shown if o.mark >= 1. and o.seen == now]
    present = {}
    for key, d, y, _ in targets:
      o = self.radar.get(key)
      if o is None or math.hypot(d - o.d, y - o.y) > 4.:
        o = Steady('car', d, y, now, d, y, now, now)
      if (d, y) != (o.d, o.y):
        o.d, o.y, o.at = d, y, now
      o.shown_d, o.shown_y = d, y
      o.judge(now, dt, 0., speed, turn, path, None)
      present[key] = o
      if o.mark >= 1. and len(o.track) > 2 and abs(o.track[-1][2] - o.track[0][2]) > 1.:
        found.append((str(key[0]), o))
    self.radar = present
    if not found:
      return None
    source, o = min(found, key=lambda row: row[1].shown_d)
    side = o.track[-1][2] - o.track[0][2] if len(o.track) > 1 else 0.
    return {'source': source, 'kind': o.kind if source == 'camera' else '', 'ahead': round(o.shown_d, 1), 'right': round(o.shown_y, 1),
            'to': 'right' if side > 0 else 'left'}


class Case:
  """One occasion from its first to its last moment, with what the car did."""
  def __init__(self, kind, now, first):
    self.kind, self.start, self.seen, self.first = kind, now, now, first
    self.engaged = self.gas = self.brake = self.moved = False
    self.blocked, self.top, self.at = 0., 0., now

  def follow(self, now, reason, state):
    dt, self.at = min(max(now - self.at, 0.), .5), now
    if reason is not None:
      self.seen = now
    self.engaged |= state['engaged']
    self.gas |= state['gas']
    self.brake |= state['brake']
    self.moved |= state['speed'] > .5
    self.top = max(self.top, state['speed'])
    self.blocked += dt if state['inside'] and state['speed'] < .3 else 0.

  def over(self, now):
    return now - self.seen > OVER or now - self.start > LONGEST

  def row(self):
    return {'case': self.kind, 'seconds': round(self.seen - self.start, 1), **self.first, 'engaged': self.engaged, 'gas': self.gas,
            'brake': self.brake, 'moved': self.moved, 'top_speed': round(self.top, 1), 'stood_on_junction': round(self.blocked, 1)}


class Recorder:
  def __init__(self, send, path=FILE):
    self.send, self.path = send, Path(path)
    self.crossing, self.cases, self.places, self.placed, self.driven, self.last = Crossing(), {}, [], None, 0., None

  def junctions_from(self, rows, driven):
    """rows: along the road from where the car was when it had driven so far."""
    self.places, self.placed = [(a + driven - FRONT, b + driven - FRONT) for a, b in rows], self.last

  def update(self, now, car, state, lead, objects, targets, path):
    """state: engaged, gas, brake. lead: (distance, speed) or None. Returns the cases that ended."""
    dt, self.last = 0. if self.last is None else min(max(now - self.last, 0.), .5), now
    speed = max(0., float(car.vEgo))
    self.driven += speed * dt
    drive = str(car.gearShifter) == 'drive'
    if self.placed is not None and now - self.placed > PLACE_AGE:
      self.places = []
    ahead = [(a - self.driven, b - self.driven) for a, b in self.places if b - self.driven > -LENGTH]
    reasons = {'keep_clear': None, 'let_pass': None}
    if drive and lead is not None and speed < SLOW:
      for place in ahead:
        found = keep_clear(place, speed, lead)
        if found is not None and place[0] < max(15., speed * 5):
          reasons['keep_clear'] = {'junction': [round(v, 1) for v in place], 'lead': [round(v, 1) for v in lead], 'speed': round(speed, 1), **found}
          break
    if drive and speed < 3.:
      found = self.crossing.update(now, objects, targets, speed, turn_rate(speed, float(car.steeringAngleDeg)), path)
      if found is not None and (speed < .3 or 'let_pass' in self.cases):
        reasons['let_pass'] = {**found, 'speed': round(speed, 1)}
    state = {**state, 'speed': speed, 'inside': any(a < 0 and b > -LENGTH for a, b in ahead)}
    ended = []
    for kind, reason in reasons.items():
      if reason is not None and kind not in self.cases:
        self.cases[kind] = Case(kind, now, reason)
      if kind in self.cases:
        case = self.cases[kind]
        # Standing on the junction is what the first case is about: it goes on until the car has left it
        case.follow(now, reason if reason is not None or not (kind == 'keep_clear' and state['inside']) else {}, state)
        if case.over(now):
          ended.append(self.cases.pop(kind).row())
    for row in ended:
      self.keep(row)
    return ended

  def keep(self, row):
    if row['case'] == 'let_pass' and row['seconds'] < .3:
      return
    self.send(row)
    try:
      self.path.parent.mkdir(parents=True, exist_ok=True)
      rows = [*read(self.path), {'time': int(time.time()), **row}][-KEEP:]  # noqa: TID251 - shown to people
      temporary = self.path.with_suffix('.tmp')
      temporary.write_text(''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in rows))
      os.replace(temporary, self.path)
    except OSError:
      pass


def read(path=FILE):
  rows = []
  try:
    for line in Path(path).read_text().splitlines()[-KEEP:]:
      value = json.loads(line)
      if isinstance(value, dict):
        rows.append(value)
  except (OSError, ValueError):
    pass
  return rows


def sample(sm, now, read_objects, radar_targets):
  """(car, state, lead, objects, targets, path) of now, None without a valid car."""
  if not (sm.valid['carState'] and sm.alive['carState']) or not sm['carState'].canValid:
    return None
  car, control = sm['carState'], sm['carControl'] if sm.alive['carControl'] else None
  state = {'engaged': bool(control is not None and control.longActive), 'gas': bool(car.gasPressed), 'brake': bool(car.brakePressed)}
  lead, objects, targets, path = None, (), (), None
  if car.vEgo < SLOW and sm.alive['radarState'] and sm.valid['radarState']:
    one = sm['radarState'].leadOne
    lead = (float(one.dRel), float(one.vLead)) if one.status else None
  if car.vEgo < 3.:
    objects = [(row[0], row[1] - FRONT, row[2], row[3] if len(row) > 3 else None) for row in read_objects(now)
               if row[0] in ('car', 'van', 'truck', 'bus', 'motorcycle', 'bicycle')]
    targets = radar_targets(sm['liveTracks']) if sm.alive['liveTracks'] else ()
    if sm.alive['modelV2'] and len(sm['modelV2'].position.x) > 1:
      xs, ys = np.array(sm['modelV2'].position.x), np.array(sm['modelV2'].position.y)
      path = lambda d: float(np.interp(d + FRONT, xs, ys)) if xs[-1] > 8. else 0.  # noqa: E731
  return car, state, lead, objects, targets, path
