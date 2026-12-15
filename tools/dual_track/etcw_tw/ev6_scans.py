"""Offline EV6 CAN-FD audit only. Do not backfill a live feed or use these scans to control the vehicle."""
from collections import Counter
from dataclasses import dataclass, field

from ..full_view import latest

FRONT = range(0x210, 0x220)
CORNER = range(0x180, 0x185)


def decode(parser, group):
  if group == FRONT:
    return [(m[f'LONG_DIST{i}'], m[f'LAT_DIST{i}'], m[f'REL_SPEED{i}'], m[f'REL_ACCEL{i}'])
            for i in (1, 2) for addr in group if (m := parser.vl[addr])[f'VALID_CNT{i}'] > 10]
  from opendbc.car.hyundai.radar_interface import corner_object_position_valid, deduplicate_corner_candidates
  candidates = []
  for addr in group:
    for slot in (1, 2):
      m = parser.vl[addr]
      uid, age, quality, d, y, v, vy, a = (m[f'SLOT{slot}_{s}'] for s in
                                         ('OBJECT_ID', 'AGE', 'QUAL_LEVEL', 'REL_POS_X', 'REL_POS_Y', 'REL_VEL_X', 'REL_VEL_Y', 'REL_ACCEL_X'))
      if quality > 0 and corner_object_position_valid(d, y) and v > -99.:
        candidates.append((2*addr+slot, uid, age, quality, d, y, v, vy, a))
  return [(d, y, v, a) for _, _, _, _, d, y, v, _, a in deduplicate_corner_candidates(candidates)]


@dataclass
class Receiver:
  group: range
  bus: int
  previous: int = 0
  streak: int = 0
  history: list = field(default_factory=list)
  payloads: dict = field(default_factory=dict)

  def __post_init__(self):
    from opendbc.can import CANParser
    front = self.group == FRONT
    self.parser = CANParser('hyundai_canfd_radar_generated' if front else 'hyundai_canfd_corner_radar_180_generated',
                            [(addr, 20 if front else 33) for addr in self.group], self.bus)

  def update(self, t, frames):
    # Only accept a whole sweep delivered in a single valid batch. Never stitch across gaps.
    valid = len(frames) == len(self.group) and {a for a, _, _ in frames} == set(self.group)
    low, high = (30, 70) if self.group == FRONT else (15, 55)
    regular = low*10**6 <= t-self.previous <= high*10**6
    self.previous = t
    self.streak = (self.streak+1 if regular else 1) if valid else 0
    points = None
    if valid and self.parser.update([(t, frames)]) != set(self.group):
      self.streak = 0
    if self.streak >= 3 and self.parser.can_valid:
      points = decode(self.parser, self.group)
      self.payloads[t] = tuple(sorted((a, bytes(data)) for a, data, _ in frames))
    self.history.append((t, points))


def consensus(receivers):
  if len(receivers) == 1:
    return receivers[0].history
  # A logger may observe both sides of the same gateway. Accept only byte-identical
  # complete batches at the same timestamp. Do not pick a winner or union tracks.
  result = []
  first = receivers[0]
  decoded = dict(first.history)
  for t in sorted({t for rx in receivers for t, _ in rx.history}):
    packet = first.payloads.get(t)
    agree = packet is not None and all(rx.payloads.get(t) == packet for rx in receivers[1:])
    result.append((t, decoded.get(t) if agree else None))
  if not any(pts is not None for _, pts in result):
    raise ValueError('ambiguous radar bus')
  return result


class Archive:
  def __init__(self):
    self.params = set()
    self.receivers = {}
    self.native = []
    self.flipped = set()
    self.last = 0

  def read(self, stream):
    for e in stream:
      k, t = e.which(), e.logMonoTime
      if k == 'carParams' and e.valid:
        cp = e.carParams
        self.params.add((cp.carFingerprint, cp.extFlags, cp.radarUnavailable))
      elif k == 'liveTracks':
        r = e.liveTracks
        good = e.valid and not any(r.errors.to_dict().values())
        self.flipped.add(r.radarTrackFlipped)
        self.native.append((t, (good, bool(r.points) or bool(r.displayPoints))))
      elif k == 'can':
        if t <= self.last:
          raise ValueError('disordered CAN timeline')
        self.last = t
        batches = {}
        if e.valid:
          for f in e.can:
            a = f.address
            if a not in FRONT and a not in CORNER:
              continue
            if f.src in (0, 1, 2) and len(f.dat) == 32:
              group = FRONT if a in FRONT else CORNER
              batches.setdefault((group, f.src), []).append((a, f.dat, f.src))
        else:
          batches = dict.fromkeys(self.receivers, ())
        for key, frames in batches.items():
          if key not in self.receivers:
            self.receivers[key] = Receiver(*key)
          self.receivers[key].update(t, frames)
      yield e
    self.native.sort(key=lambda row: row[0])

  def qualify(self, *, audit=False):
    from opendbc.car.hyundai.values import HyundaiExtFlags
    if len(self.params) != 1 or self.flipped != {False} or not self.native:
      raise ValueError('ambiguous radar metadata')
    car, flags, unavailable = next(iter(self.params))
    required = HyundaiExtFlags.RADAR_GROUP1 | HyundaiExtFlags.CORNER_RADAR_OBJECTS_180
    if car != 'KIA_EV6' or flags & required != required:
      raise ValueError('unsupported radar profile')
    if not audit and (not unavailable or any(has_data for _, (_, has_data) in self.native)):
      raise ValueError('cannot replace native tracks')
    selected = {}
    for (group, _), receiver in self.receivers.items():
      if any(points is not None for _, points in receiver.history):
        selected.setdefault(group, []).append(receiver)
    if set(selected) != {FRONT, CORNER}:
      raise ValueError('missing qualified receiver')
    return {group: consensus(members) for group, members in selected.items()}

  def recover(self, rows):
    histories = self.qualify()
    result = []
    for row in rows:
      t = row[7]
      valid, _ = latest(self.native, t, 150_000_000, (False, False))
      points = []
      if valid:
        for group, ttl in ((FRONT, 70_000_000), (CORNER, 55_000_000)):
          points.extend(latest(histories[group], t, ttl, None) or ())
      result.append((*row[:4], points, *row[5:]))
    return result


def compare(stream):
  """Compare complete sweeps with recorded native objects. Never mix the two sources."""
  archive = Archive()
  recorded = []
  for e in archive.read(stream):
    if e.which() != 'liveTracks' or not e.valid or any(e.liveTracks.errors.to_dict().values()):
      continue
    r = e.liveTracks
    for group, name, t in ((FRONT, 'frontRadar', e.logMonoTime), (CORNER, 'corner180', r.cornerScanMonoTime)):
      pts = [(p.dRel, p.yRel, p.vRel, p.aRel) for p in r.points if str(p.radarSource) == name and p.measured]
      if pts and 0 < t <= e.logMonoTime:
        recorded.append((group, name, t, pts, e.logMonoTime))
  histories = archive.qualify(audit=True)
  counts = Counter()
  def signature(pts):
    return sorted(tuple(round(x, 3) for x in p) for p in pts)
  for group, name, t, pts, published in recorded:
    counts[name+'_recorded'] += 1
    scanned = latest(histories[group], t, 25_000_000 if group == FRONT else 0, None)
    # The corner clock is the oldest slot. A subsequent partial sweep before publication can mix slots.
    if group == CORNER and latest(histories[group], published, 55_000_000, None) is not scanned:
      continue
    if scanned is not None:
      counts[name+'_compared'] += 1
      counts[name+'_identical'] += int(signature(pts) == signature(scanned))
  return counts
