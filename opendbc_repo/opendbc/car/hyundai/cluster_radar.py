import binascii
import math

import numpy as np


def healthy_radar(errors):
  return not (errors.canError or errors.radarFault or errors.wrongConfig or errors.radarUnavailableTemporary)


def fresh_corner_scan(event, now):
  stamp = event.liveTracks.cornerScanMonoTime
  return stamp if 0 < stamp <= event.logMonoTime <= now and now - stamp <= 150_000_000 else 0


class EV6ClusterCorners:
  """Measured adjacent-lane corner targets for the instrument cluster only."""

  def __init__(self):
    self.stamp = 0
    self.expires = 0
    self.previous = {}
    self.neighbors = {}

  def update(self, event, model, now):
    data = event.liveTracks
    # liveTracks can republish the same corner scan on the front radar's clock.
    # Only a new physical scan can confirm motion or renew an icon.
    stamp = fresh_corner_scan(event, now)
    valid = event.valid and healthy_radar(data.errors)
    source = data.displayPoints if data.hasDisplayData else data.points
    if (stamp and stamp == self.stamp and valid and len(source) and model is not None and
        0 < model.timestampEof <= now <= self.expires and now - model.timestampEof <= 250_000_000):
      return
    points = ((str(p.radarSource), p.trackId, p.dRel, p.yRel, p.vLead) for p in source
              if p.measured and str(p.radarSource) in ("corner180", "corner235"))
    self.observe(stamp, model, now, points, valid)

  def observe(self, stamp, model, now, points, valid):
    previous = self.previous if 0 < stamp - self.stamp <= 150_000_000 else {}
    self.expires = 0
    self.previous = {}
    self.neighbors = {}
    if stamp <= self.stamp or not 0 <= now - stamp <= 150_000_000:
      return
    self.stamp = stamp
    if not (valid and model is not None and model.timestampEof and 0 <= now - model.timestampEof <= 250_000_000
            and len(model.laneLines) == len(model.laneLineProbs) == 4):
      return
    self.expires = min(stamp + 150_000_000, model.timestampEof + 250_000_000)

    lines = []
    for line, prob in zip(model.laneLines, model.laneLineProbs, strict=True):
      x, y = list(line.x), list(line.y)
      if (prob >= .5 and 2 <= len(x) == len(y) <= 64 and all(math.isfinite(v) for v in (*x, *y))
          and all(a < b for a, b in zip(x, x[1:]))):
        lines.append((np.asarray(x), np.asarray(y)))
      else:
        lines.append(None)

    def boundary(index, distance):
      line = lines[index]
      if line is not None and line[0][0] <= distance <= line[0][-1]:
        return np.interp(distance, *line)
      return None

    for source, track_id, d, y, speed in points:
      # These sensors clip alongside/behind objects to zero longitudinal range.
      # A stationary return can also be roadside infrastructure.
      if not (1 <= d <= 110 and 0.1 <= abs(y) <= 12.7 and math.isfinite(speed) and abs(speed) > 2.5):
        continue
      side = "LF" if y > 0 else "RF"
      x = d + 1.52  # model camera reference
      start = 0 if side == "LF" else 2
      left, right = boundary(start, x), boundary(start + 1, x)
      if left is None or right is None:
        # When only the outer stripe is lost, bound a measured contact to one
        # ego-lane width beyond the inner stripe, at the contact's own range.
        outer = 0 if side == "LF" else 3
        if not 0 <= model.laneLineProbs[outer] < .5:
          continue
        inner_left, inner_right = boundary(1, x), boundary(2, x)
        if inner_left is None or inner_right is None or not 2.4 <= inner_right - inner_left <= 5:
          continue
        width = inner_right - inner_left
        left, right = (inner_left - width, inner_left) if side == "LF" else (inner_right, inner_right + width)
      if not (2.4 <= right - left <= 5 and left + 0.3 < -y < right - 0.3):
        continue
      key = (source, track_id, side)
      self.previous[key] = (d, y)
      last = previous.get(key)
      if last and abs(d - last[0]) <= 5 and abs(y - last[1]) <= 1:
        if side not in self.neighbors or d < self.neighbors[side][0]:
          self.neighbors[side] = (d, abs(y))

  def fill(self, values, now, *, stock=None):
    if self.stamp <= now <= self.expires:
      for side, (distance, lateral) in self.neighbors.items():
        if not values.get(f"{side}_DETECT") and not (stock and stock.get(f"{side}_DETECT")):
          values[f"{side}_DETECT"] = 1
          values[f"{side}_DETECT_DISTANCE"] = distance
          values[f"{side}_DETECT_LATERAL"] = lateral


class DisplayCornerReceiver:
  """Read complete physical corner scans independently of the front radar publication clock."""

  def __init__(self, buses, live=None, *, family=0x180):
    from opendbc.can.dbc import DBC
    count, prefixes = {0x180: (5, ("SLOT1_", "SLOT2_")), 0x235: (20, ("OBJ_",))}[family]
    self.addresses = range(family, family + count)
    signals = DBC(f"hyundai_canfd_corner_radar_{family:x}_generated").addr_to_msg[family].sigs
    self.slots = [tuple(signals[prefix+field] for field in ("QUAL_LEVEL", "AGE", "OBJECT_ID", "REL_POS_X", "REL_POS_Y", "REL_VEL_X"))
                  for prefix in prefixes]
    self.pending = {bus: {} for bus in buses}
    self.bus = None
    self.counter = None
    self.last_scan = 0
    self.corners = EV6ClusterCorners()
    self.live = live

  def _points(self, group, bus, v_ego):
    from opendbc.can.parser import get_raw_value

    def physical(payload, sig):
      return get_raw_value(payload, sig) * sig.factor + sig.offset

    for addr, (_, payload) in group.items():
      for slot, (quality, age, identity, x, y, vx) in enumerate(self.slots):
        if 0 < get_raw_value(payload, quality) <= 100 and get_raw_value(payload, age) > 0:
          v_rel = physical(payload, vx)
          if v_rel > -99.:
            yield bus, (addr, slot, get_raw_value(payload, identity)), physical(payload, x), physical(payload, y), v_ego + v_rel

  def fill(self, values, now, *, stock=None):
    self.corners.fill(values, now, stock=stock)
    if self.live is not None:
      self.live.fill(values, now, stock=stock)

  def update(self, can_packets, model, car, now):
    for stamp, frames in can_packets:
      if stamp <= self.last_scan or not 0 <= now - stamp <= 100_000_000:
        continue
      for address, data, bus in frames:
        if bus not in self.pending or address not in self.addresses or len(data) != 32:
          continue
        if bus != self.bus and self.bus is not None and stamp - self.last_scan <= 100_000_000:
          continue
        group = self.pending[bus]
        checksum = binascii.crc_hqx(address.to_bytes(2, "little"), binascii.crc_hqx(data[2:], 0)) ^ 0x9f5b
        if int.from_bytes(data[:2], "little") != checksum:
          group.clear()
          continue
        group[address] = (stamp, data)
        if len(group) != len(self.addresses):
          continue
        counter = data[2]
        if not all(payload[2] == counter and 0 <= stamp - t <= 20_000_000 for t, payload in group.values()):
          continue
        if self.bus == bus and self.counter == counter and stamp - self.last_scan <= 100_000_000:
          group.clear()
          continue
        if self.bus != bus or self.counter is None or (self.counter + 1) % 256 != counter or stamp - self.last_scan > 100_000_000:
          self.corners.previous.clear()
        self.bus, self.counter, self.last_scan = bus, counter, stamp
        self.corners.observe(stamp, model, now, self._points(group, bus, car.vEgo), car.canValid and not car.canTimeout)
        group.clear()


EV6DisplayCorner180 = DisplayCornerReceiver
