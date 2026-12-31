"""Kia HDA2 display tracking from andy741217's radartrack branch.

Sector tracking is based on opendbc f42dd7b and the EV6 object list on
3694d38e. All inferred and decoded rear contacts use displayPoints.
"""
import binascii
import math
import struct
from collections import deque
from dataclasses import dataclass

from opendbc.car import structs
from opendbc.car.moving_contacts import MOVING, Movers, ground_speed, turn_rate

MS = 1_000_000
SCAN_AGE = 150 * MS
# Same dedicated display IDs as radartrack. corner430 is its wire-compatible
# display tag. We never decode the unrelated 0x430 bins as vehicle objects.
SCAN_IDS = (2000, 2001)
OFFSETS = (3, 8, 12, 16, 20, 24, 28)
SECTORS = {base + group: (side, group) for side, base in enumerate((0x270, 0x288)) for group in range(7)}
EV6_OBJECT_ADDRS = range(0x279, 0x280)
OBJECT_AGE = 200 * MS
OBJECT_HOLD = 1000 * MS
STOPPED_CONFIRM = 300 * MS
STOPPED_SPEED = 2.0  # m/s
# Every vehicle behind, from all slots of both object lists (andy741217 angle-servo 4dcf38c50 and b4d0befe4).
# Behind us on the left the first list has only the last 20 m, the second one overtaking cars from 60 m.
# These IDs are for scenes only. The factory cluster keeps its two side slots above.
SURROUND_BANKS = (range(0x279, 0x288), range(0x241, 0x250))  # the first one wins for a car that both report
SURROUND_SAME_SPEED = 2.      # m/s between the reports of the two banks for one car
STEERING_SENSORS = 0x125
SURROUND_FIRST_ID, SURROUND_LAST_ID = 2100, 9999
SURROUND_X = (-60., -1.)      # m from the front bumper to the centre of the object
SURROUND_Y = 13.
BEHIND = -100.                # m, vehicles in the lanes behind us up to here are told apart from displayPoints
STILL_X, STILL_Y, STILL_MOST = (-12., 6.), (1.2, 7.), 12  # what stands beside us and right behind
DRIVES, SURE = 2.5, 3         # m/s over ground, reports in a row after which the radar's own word counts that it drives
SURROUND_Y_OFFSET = .3        # puts followers at 0 and both adjacent lanes at the same distance
REAR_DISPLAY_LIMIT = 24.8  # ADRV rear raw codes 249 and 250 do not locate an object.


def is_rear_scan(point):
  return str(point.radarSource) == "corner430" and point.trackId in SCAN_IDS


def is_surround(point):
  return str(point.radarSource) == "corner430" and SURROUND_FIRST_ID <= point.trackId <= SURROUND_LAST_ID


def is_rear_display(point):
  return is_rear_scan(point) or is_surround(point)


def _valid(address, data, size):
  if len(data) != size:
    return False
  crc = binascii.crc_hqx(address.to_bytes(2, 'little'), binascii.crc_hqx(data[2:], 0))
  return int.from_bytes(data[:2], 'little') == (crc ^ {16: 0x041d, 24: 0x819d, 32: 0x9f5b}[size])


@dataclass(frozen=True)
class RearObject:
  identity: int
  x: float
  y: float
  vx: float
  stamp: int
  # As the radar itself tells it, found by andy741217 (opendbc 674174930). Agrees with our own sums within .2 m/s and 2 degrees while we drive straight.
  speed: float = math.nan    # m/s over ground
  heading: float = math.nan  # rad to the left
  state: int = 0             # 1 stands, 2 has been seen driving
  guessed: bool = False      # not measured in this report

  @property
  def drives(self):
    return self.state == 2 and not self.guessed and self.speed > DRIVES


def _decode_object(data, stamp):
  value = int.from_bytes(data, 'little')
  if (value >> 64) & 0x7ff == 0x7ff and (value >> 75) & 0x1fff == 0:
    return None

  def signed(start, width):
    sign = 1 << (width - 1)
    raw = (value >> start) & ((sign << 1) - 1)
    return ((raw ^ sign) - sign) * .1

  return RearObject((value >> 24) & 0x3f, signed(64, 12), signed(76, 11), signed(87, 11), stamp, ((value >> 128) & 0x3ff) * .1,
                    math.radians(signed(138, 9) * 10), (value >> 58) & 3, bool((value >> 61) & 1))


def motion(obj):
  if obj.state != 2 or not math.isfinite(obj.heading):
    return 'stands' if obj.state == 1 else 'unknown'
  if obj.speed < .5:
    return 'stopped'
  angle = abs(obj.heading)
  return 'ahead' if angle < math.radians(60) else 'oncoming' if angle > math.radians(120) else 'crossing'


@dataclass
class ObjectSelection:
  target: RearObject
  confirmed: int
  challenger: RearObject | None = None
  challenge_since: int = 0
  stopped_since: int = 0


def _same_object(a, b):
  # The radar can reuse an ID in another slot or for a different car.
  return a.identity == b.identity and abs(a.x - b.x) < 2.0 and abs(a.y - b.y) < 1.5


def _returns(group):
  # radartrack uses the first 49 of 56 sectors. Byte 7 isn't a return.
  hits = {}
  for index, data in group.items():
    for i, offset in enumerate(OFFSETS):
      raw, code, flags = struct.unpack_from('<HBB', data, offset)
      if flags == 2 and code != 13 and 100 <= raw <= 1000:
        hits[7 * index + i] = raw
  return hits


def _pairs(hits):
  return [(raw, j) for j, raw in hits.items()
          if any(k in hits and abs(hits[k] - raw) <= 75 for k in (j - 1, j + 1))]


def _project(raw, sector):
  # Provisional scan origin and icon-centre offset from ev6_research.
  # Positive x is forward. Lateral sign is applied only at publication.
  centre = sector + .5 - 20
  r = raw * .01
  if centre < 0:
    x, y = centre * .5, r
  else:
    angle = math.radians(centre * 2.5)
    x, y = r * math.sin(angle), r * math.cos(angle)
  return (x + .5 if x > .2 else min(x, -.2) - .5), y


class _Side:
  def __init__(self):
    self.group = {}
    self.counter = None
    self.first = 0
    self.run = deque(maxlen=3)
    self.confirmed = self.progress = 0
    self.x = self.y = self.v = 0.
    self.front = False
    self.crossing = 0
    self.last_pair = 0

  def confirm_cycle(self, t):
    # ECAN and ACAN arrive independently. Pair a trailing blind-spot
    # indication with this cycle only, never refresh an old measurement.
    if len(self.run) == 3 and not self.confirmed:
      last, raw, slot = self.run[-1]
      if 0 <= t - last <= 25 * MS and last - self.run[0][0] >= 60 * MS and last == self.last_pair:
        self.confirmed = t
        self.progress, self.anchor = last, (raw, slot)

  def observe(self, t, index, data, bcw, ev6):
    if data[2] != self.counter:
      self.counter, self.first = data[2], t
      self.group.clear()
    if t - self.first > 25 * MS or index in self.group:
      return
    self.group[index] = data
    if len(self.group) != 7:
      return

    hits = _returns(self.group)
    pairs = _pairs(hits)
    single = False
    if self.run:
      last, old, sector = self.run[-1]
      age = t - last
      if age < 20 * MS:
        return
      if age >= SCAN_AGE or (len(self.run) < 3 and age > 85 * MS):
        self.run.clear()
      else:
        pairs = [(v, j) for v, j in pairs if abs(v - old) <= 100 and -3 <= j - sector <= 7]
        # A return can briefly occupy just one sector as the neighbour passes.
        # Only follow an established rear track with fresh BCW and an
        # unambiguous range close to its previous sector. Never seed from it.
        if (ev6 and not pairs and self.confirmed and not self.front and bcw and 0 <= t - bcw < SCAN_AGE
            and t - self.last_pair <= 110 * MS and age <= 85 * MS):
          nearby = [(v, j) for j, v in hits.items() if j < 20 and abs(j-sector) <= 1 and abs(v-old) <= 25]
          if len(nearby) == 1:
            pairs, single = nearby, True
    if not self.run:
      self.confirmed = self.progress = self.crossing = 0
      self.front = False
      pairs = [(v, j) for v, j in pairs if v <= 630 and j <= 24]
    if not pairs:
      return
    raw, slot = min(pairs)
    x, y = _project(raw, slot)
    if not 1.4 <= y <= 9:
      return
    if self.run:
      dt = (t - self.run[-1][0]) * 1e-9
      predicted = self.x + self.v * dt
      error = max(-1., min(1., x - predicted))
      self.x = predicted + .6 * error
      self.v = max(-15., min(15., self.v + .2 * error / dt))
      self.y += .5 * (y - self.y)
    else:
      self.x, self.y, self.v = x, y, 0.
    self.run.append((t, raw, slot))
    if not single:
      self.last_pair = t
    # Require two physical observations across the boundary before swapping slots.
    crossed = (x < -1.1 and self.x < 0) if self.front else (x > 1.1 and self.x > 0)
    self.crossing = self.crossing + 1 if crossed else 0
    if self.crossing >= 2:
      self.front = not self.front
      self.crossing = 0
    if len(self.run) < 3 or t - self.run[0][0] < 60 * MS:
      return
    if bcw and 0 <= t - bcw < SCAN_AGE:
      self.confirmed = bcw
      self.progress, self.anchor = t, (raw, slot)
    elif self.confirmed:
      v, j = self.anchor
      if t - self.progress >= 450 * MS or t - self.confirmed >= 1200 * MS:
        self.confirmed = 0
      elif abs(raw - v) >= 25 or slot >= j + 2:
        self.progress, self.anchor = t, (raw, slot)

  def point(self, now, side, speed):
    if not self.confirmed or not 0 <= now - self.confirmed < 1200 * MS or now - self.progress >= 450 * MS:
      return None
    age = now - self.run[-1][0]
    if not 0 <= age < SCAN_AGE:
      return None
    x = self.x + self.v * min(age, 50 * MS) * 1e-9
    x = max(x, .3) if self.front else min(x, -.3)
    y = min(self.y + .5, 6.3)
    return structs.RadarData.RadarPoint(trackId=SCAN_IDS[side], radarSource='corner430', measured=True,
                                        dRel=x, yRel=-y if side else y, vRel=self.v, vLead=speed + self.v,
                                        aRel=math.nan, yvRel=math.nan)


class SurroundTracker:
  """Vehicles directly behind and in the lanes beside them. Display only."""
  def __init__(self):
    self.slots = {}
    self.tracks = {}  # our number -> (bank, object)
    self.next_id = SURROUND_FIRST_ID
    self.movers = Movers()
    self.sure = {}    # our number -> reports in a row in which the radar says that it drives
    self.behind = {}  # as update() returns, up to BEHIND

  def observe(self, address, data, stamp):
    if _valid(address, data, 24):
      previous = self.slots.get(address)
      if previous is None or previous[0] != data[2]:
        self.slots[address] = data[2], _decode_object(data, stamp)
    else:
      self.slots.pop(address, None)

  def _number(self):
    number = self.next_id
    while number in self.tracks:
      number = SURROUND_FIRST_ID if number >= SURROUND_LAST_ID else number + 1
    self.next_id = SURROUND_FIRST_ID if number >= SURROUND_LAST_ID else number + 1
    return number

  def _objects(self, now):
    """(bank, object), one per vehicle. The banks overlap and report up to one cycle apart."""
    found = [(bank, obj) for bank, addresses in enumerate(SURROUND_BANKS) for address in addresses
             if (obj := self.slots.get(address, (0, None))[1]) is not None and 0 <= now - obj.stamp < OBJECT_AGE
             and BEHIND < obj.x < SURROUND_X[1] and abs(obj.y) < SURROUND_Y]
    first = [obj for bank, obj in found if bank == 0]
    return [(bank, obj) for bank, obj in found if bank == 0 or not any(
      abs(obj.x + obj.vx * (other.stamp - obj.stamp) * 1e-9 - other.x) < 2.5 and abs(obj.y - other.y) < 1.5
      and abs(obj.vx - other.vx) < SURROUND_SAME_SPEED for other in first)]

  def update(self, now, speed, turn=0.):
    """{track id: object}. The radar reuses its own IDs, also within one cycle."""
    self.tracks = old = {number: track for number, track in self.tracks.items() if 0 <= now - track[1].stamp < 2 * OBJECT_AGE}
    waiting, tracks = self._objects(now), {}
    # The same radar ID in the same bank first, then vehicles that the other bank took over.
    for takeover in (False, True):
      left = []
      for bank, obj in waiting:
        best = None
        for number, (last_bank, last) in old.items():
          if number in tracks or (last_bank == bank or abs(last.vx - obj.vx) >= SURROUND_SAME_SPEED if takeover else
                                  last_bank != bank or last.identity != obj.identity):
            continue
          miss = math.hypot(last.x + last.vx * (obj.stamp - last.stamp) * 1e-9 - obj.x, last.y - obj.y)
          if miss < 2. and (best is None or miss < best[0]):
            best = miss, number
        if best is None:
          left.append((bank, obj))
        else:
          tracks[best[1]] = bank, obj
      waiting = left
    for bank, obj in waiting:
      number = self._number()
      self.tracks[number] = tracks[number] = bank, obj
    self.tracks = tracks
    speeds = {number: ground_speed(speed + obj.vx, obj.y, turn) for number, (_, obj) in tracks.items()}
    vehicles = self.movers.update(list(speeds.items()), speed, now * 1e-9)
    self.sure = {number: self.sure.get(number, (0, 0)) if obj.stamp == self.sure.get(number, (0, 0))[1] else
                 (self.sure.get(number, (0, 0))[0] + 1 if obj.drives else 0, obj.stamp) for number, (_, obj) in tracks.items()}
    vehicles = vehicles | {number for number, (reports, _) in self.sure.items() if reports >= SURE}
    # Oncoming traffic that has already passed is not coming from behind.
    shown = sorted(((n, tracks[n][1]) for n in vehicles if speeds[n] > -MOVING), key=lambda item: -item[1].x)
    result = {}
    for number, obj in shown:
      if not any(abs(obj.x - other.x) < 3. and abs(obj.y - other.y) < 1.2 for other in result.values()):
        result[number] = obj
    self.behind = result
    return {number: obj for number, obj in result.items() if obj.x > SURROUND_X[0]}

  def still(self, now):
    """What stands beside us: parked cars, posts, rails. Nearest first."""
    found = []
    for addresses in SURROUND_BANKS:
      for address in addresses:
        obj = self.slots.get(address, (0, None))[1]
        if (obj is not None and 0 <= now - obj.stamp < OBJECT_AGE and obj.state == 1 and not obj.guessed and STILL_X[0] < obj.x < STILL_X[1]
            and STILL_Y[0] < abs(obj.y) < STILL_Y[1] and not any(abs(obj.x - o.x) < 1.5 and abs(obj.y - o.y) < 1. for o in found)):
          found.append(obj)
    return sorted(found, key=lambda o: math.hypot(o.x, o.y))[:STILL_MOST]


class RearScanTracker:
  def __init__(self, acan, ecan, *, ev6=False, object_list=False, list_only=False):
    # list_only: a car without HDA II. Only the vehicles behind for the scenes, nothing for the slots of the factory cluster.
    self.list_only, self.list_bus = list_only, None
    self.acan, self.ecan = acan, ecan
    self.ev6 = ev6
    self.object_list = object_list or ev6 or list_only
    self.clear()

  def clear(self):
    self.steering = 0, 0.  # stamp, degrees to the left
    self.surround = SurroundTracker()
    self.sides = [_Side(), _Side()]
    self.bcw = [0, 0]
    self.bcw_flags = (None, None)
    self.last = self.bcw_time = 0
    self.bcw_counter = None
    self.objects = {}
    self.object_scan = ()
    self.selected_objects = [None, None]

  def _update_objects(self, address, data, stamp):
    if not _valid(address, data, 24):
      self.objects.pop(address, None)
      self.object_scan = ()
      return
    previous = self.objects.get(address)
    if previous is not None and previous[1] == data[2]:
      return
    self.objects[address] = stamp, data[2], _decode_object(data, stamp)
    if not self.ev6 and len(self.objects) == len(EV6_OBJECT_ADDRS):
      group = tuple(self.objects.values())
      if all(counter == data[2] and 0 <= stamp - ts <= 25 * MS for ts, counter, _ in group):
        # Only accept the EV6 layout on another platform after seeing the
        # complete 24-byte list on its actual ACAN connection.
        self.object_scan = group

  def update(self, packets):
    if not packets:
      self.clear()
      return
    for t, frames in packets:
      if t < self.last or t - self.last >= SCAN_AGE or (self.bcw_time and t - self.bcw_time >= SCAN_AGE):
        self.clear()
      self.last = t
      for address, data, bus in frames:
        if bus == self.ecan and address == 0x1ba:
          if not _valid(address, data, 24):
            self.clear()
            self.last = t
          elif data[2] != self.bcw_counter:
            self.bcw_counter, self.bcw_time = data[2], t
            self.bcw_flags = (data[3] >> 6, data[4] & 3)
            for i, flag in enumerate(self.bcw_flags):
              self.bcw[i] = t if flag in (1, 2) else 0
              if flag == 3:
                self.sides[i] = _Side()
                self.selected_objects[i] = None
              elif self.ev6 and self.bcw[i]:
                self.sides[i].confirm_cycle(t)
        elif self.list_only and any(address in bank for bank in SURROUND_BANKS):
          # Which bus the camera harness gives us is not known for these cars. Stay with the first one that has the list.
          if self.list_bus is None and bus in (self.acan, self.ecan) and _valid(address, data, 24):
            self.list_bus = bus
          if bus == self.list_bus:
            self.surround.observe(address, data, t)
            if address in EV6_OBJECT_ADDRS:
              self._update_objects(address, data, t)
        elif bus == self.acan and address in SECTORS and not self.list_only:
          side, index = SECTORS[address]
          if _valid(address, data, 32):
            self.sides[side].observe(t, index, data, self.bcw[side], self.ev6)
          else:
            self.sides[side] = _Side()
        elif bus == self.ecan and address == STEERING_SENSORS:
          if _valid(address, data, 16):
            self.steering = t, -.1 * int.from_bytes(data[3:5], 'little', signed=True)
        elif self.object_list and bus == self.acan and any(address in bank for bank in SURROUND_BANKS):
          self.surround.observe(address, data, t)
          if address in EV6_OBJECT_ADDRS:
            self._update_objects(address, data, t)

  def _object_point(self, side, speed):
    now = self.last
    sign = -1 if side else 1
    packets = self.objects.values() if self.ev6 else self.object_scan
    rows = [obj for stamp, _, obj in packets
            if obj is not None and 0 <= now - stamp < OBJECT_AGE
            and -25. <= obj.x <= -.3 and 1.5 <= sign * obj.y <= 5.0 and obj.vx >= -3.0]
    held = self.selected_objects[side]
    matching = [obj for obj in rows if held is not None and _same_object(obj, held.target)]
    same = min(matching, key=lambda obj: abs(obj.x - held.target.x), default=None)
    bcw = self.bcw[side]
    confirmed_now = bcw and 0 <= now - bcw < SCAN_AGE
    if not rows:
      self.selected_objects[side] = None
      return None

    best = max(rows, key=lambda obj: obj.x)
    confirmed_recently = same is not None and 0 < held.confirmed <= now < held.confirmed + OBJECT_HOLD
    if (not confirmed_now and abs(speed) < STOPPED_SPEED and self.bcw_flags[side] == 0
        and 0 <= now - self.bcw_time < SCAN_AGE):
      # Only advance confirmation with new object measurements. A cached
      # position or a slot ID reused after a gap cannot establish a track.
      continuous = same is not None and 0 <= same.stamp - held.target.stamp < OBJECT_AGE
      target = same if continuous else best
      since = held.stopped_since if continuous and held.stopped_since else target.stamp
      selection = ObjectSelection(target, held.confirmed if continuous else 0, stopped_since=since)
      self.selected_objects[side] = selection
      if not (continuous and confirmed_recently) and target.stamp - since < STOPPED_CONFIRM:
        return None
    elif confirmed_now or confirmed_recently:
      selection = ObjectSelection(best, bcw)
      if same is not None:
        selection = ObjectSelection(same, bcw if confirmed_now else held.confirmed)
        if confirmed_now and best.x - same.x > 2.0:
          since = held.challenge_since if held.challenger is not None and _same_object(best, held.challenger) else now
          if now - since >= 200 * MS:
            selection.target = best
          else:
            selection.challenger, selection.challenge_since = best, since
    else:
      self.selected_objects[side] = None
      return None
    self.selected_objects[side] = selection
    obj = selection.target
    return structs.RadarData.RadarPoint(trackId=SCAN_IDS[side], radarSource='corner430', measured=True,
                                        dRel=obj.x, yRel=obj.y, vRel=obj.vx, vLead=speed + obj.vx,
                                        aRel=math.nan, yvRel=math.nan)

  def _surround_points(self, speed, scans):
    if not self.object_list:
      return []
    # While we turn, parked cars beside us seem to move.
    stamp, angle = self.steering
    turn = turn_rate(speed, angle) if stamp and 0 <= self.last - stamp < OBJECT_AGE else 0.
    objects = self.surround.update(self.last, speed, turn)
    if not self.ev6 and not (self.object_scan and all(0 <= self.last - stamp < OBJECT_AGE for stamp, _, _ in self.object_scan)):
      return []  # the layout has not been confirmed on this car
    points = []
    for number, obj in objects.items():
      y = obj.y + SURROUND_Y_OFFSET
      if not any(abs(obj.x - p.dRel) < 2.5 and abs(y - p.yRel) < 1.5 for p in scans):
        points.append(self._told(number, obj, speed))
    return points

  @staticmethod
  def _told(number, obj, speed):
    return structs.RadarData.RadarPoint(trackId=number, radarSource='corner430', measured=True, dRel=obj.x, yRel=obj.y + SURROUND_Y_OFFSET,
                                        vRel=obj.vx, vLead=speed + obj.vx, aRel=math.nan, yvRel=math.nan, motion=motion(obj),
                                        heading=obj.heading if math.isfinite(obj.heading) else 0.)

  def publish(self, result, speed):
    if any(result.errors.to_dict().values()):
      self.clear()
      return
    scans = []
    for i, side in enumerate(self.sides if self.bcw_time and not self.list_only else ()):
      obj = self._object_point(i, speed) if self.object_list else None
      point = obj if obj is not None else side.point(self.last, i, speed)
      if point is not None:
        scans.append(point)
    behind = self._surround_points(speed, scans)
    if self.ev6:  # checked on this car only
      result.behind = [self._told(number, obj, speed) for number, obj in self.surround.behind.items()]
      result.standing = [self._told(0, obj, speed) for obj in self.surround.still(self.last)]
    if not scans and not behind:
      return
    stamp = result.cornerScanMonoTime
    native_fresh = (not result.hasCornerScanClock and not stamp) or (stamp > 0 and 0 <= self.last - stamp <= SCAN_AGE)
    points = []
    for p in result.displayPoints if result.hasDisplayData else result.points:
      # An old object republished on the front radar clock cannot mask a new scan.
      if native_fresh and p.measured and p.dRel >= 1 and str(p.radarSource) in ('corner180', 'corner235'):
        match = next((s for s in scans if abs(p.dRel - s.dRel) < 2 and abs(p.yRel - s.yRel) < 1.2), None)
        if match is not None:
          # At x=0 retain one display point in the confirmed quadrant.
          # Never remove the native object from the control point list.
          if self.ev6 and match.dRel < 0:
            continue
          scans.remove(match)
      points.append(p)
    if scans or behind:
      result.displayPoints = points + scans + behind
      result.hasDisplayData = True
