"""Experimental interpretations only. No control or messaging dependencies."""
CORNERS = set(range(0x180, 0x185))
PROBES = set(range(0x1b6, 0x1ba)) | {0x1fb}
FRONT = set(range(0x210, 0x220))
SHORT = set(range(0x241, 0x250)) | set(range(0x279, 0x288))
RAW = set(range(0x270, 0x278)) | set(range(0x288, 0x290)) | set(range(0x2bb, 0x2bf))
BUS1 = CORNERS | PROBES | FRONT | SHORT | RAW | {0x240, 0x278}
HEADER = "mono_ns bus id hex slot quality object_id x_m y_m vx_mps signed13_m offset_m signed14_m flag bit_index direction_m u11 u12 u13 u14 guess11_m acc_m left right event".split()


def signed(raw, width):
  sign = 1 << (width - 1)
  return (raw ^ sign) - sign


def decode(bus, addr, data):
  if bus == 0 and addr == 0x1ba and len(data) == 24:
    yield dict(left=data[3] >> 6, right=data[4] & 3)
  elif bus == 2 and addr == 0x1a0 and len(data) == 32:
    v = data[3] | ((data[4] & 7) << 8)
    yield dict(acc_m=v / 10 if v < 2046 else '')
  elif bus == 1 and addr in SHORT and len(data) == 24:
    r = int.from_bytes(data[8:10], 'little')
    yield dict(u11=r & 2047, u12=r & 4095, u13=r & 8191, u14=r & 16383,
               guess11_m=(r & 2047) / 10 if r & 2047 != 2047 else '')
  elif bus == 1 and len(data) == 32 and (addr in CORNERS or addr in PROBES or addr in FRONT):
    for slot in (1, 2):
      r = int.from_bytes(data[(slot-1)*16:slot*16], 'little')
      if addr in FRONT:
        yield dict(slot=slot, x_m=(r >> 64 & 4095)/20, y_m=signed(r >> 76 & 4095, 12)/20,
                   vx_mps=signed(r >> 88 & 16383, 14)/100)
        continue
      u = r >> 64 & 8191
      flag = r >> 77 & 1
      yield dict(slot=slot, quality=r >> 24 & 127, object_id=r >> 44 & 127,
                 x_m=u/20, y_m=((r >> 78 & 4095)-2048)/20, vx_mps=((r >> 91 & 4095)-2000)/20,
                 signed13_m=signed(u, 13)/20, offset_m=(u-2048)/20,
                 signed14_m=signed(r >> 64 & 16383, 14)/20, flag=flag,
                 bit_index=77 + (slot-1)*128, direction_m=(-u if flag else u)/20)
  else:
    yield {}


class SideEntry:
  """Detect first near-side observation followed by forward motion, not a confirmed pass."""
  def __init__(self):
    self.previous = {}
    self.short_motion = False
    self.pending = {}

  def observe(self, t, row):
    if not row.get('quality'):
      return ''
    key = row['object_id']
    x, y, vx = row['x_m'], row.get('y_m', 0), row.get('vx_mps', 0)
    prev = self.previous.get(key)
    self.previous[key] = t, x, y
    if prev is None or t - prev[0] > 250_000_000:
      self.pending.pop(key, None)
      if x <= 5 and 1.4 <= abs(y) <= 4.5 and 0.5 <= vx <= 45:
        self.pending[key] = t, x, y
      return ''
    if key not in self.pending:
      return ''
    start, x0, y0 = self.pending[key]
    if (t - start > 1_000_000_000 or abs(y-y0) > 1 or x < x0-.3 or not 0 < vx <= 45 or
        abs(x-prev[1]) > 1 + 45 * max(0, t-prev[0])/1e9):
      self.pending.pop(key)
    elif t-start >= 50_000_000 and (x-x0 >= .3 or (
        self.short_motion and start < prev[0] < t and x0 < prev[1] < x and x-x0 >= .149
        and abs(x-x0-vx*(t-start)/1e9) <= .1 and abs(y-y0) <= .3)):
      self.pending.pop(key)
      return 'SIDE_ENTRY_L' if y0 > 0 else 'SIDE_ENTRY_R'
    return ''


class Events:
  def __init__(self):
    self.entry = SideEntry()
    self.last = {}
    self.bcw = None

  def update(self, t, addr, row):
    if 'left' in row:
      state = row['left'], row['right']
      old, self.bcw = self.bcw, state
      if state != old and (old is not None or any(state)):
        return 'BCW_CHANGE'
    if addr in CORNERS and row.get('quality'):
      key = row['object_id']
      x = row['x_m']
      old = self.last.get(key)
      self.last[key] = t, x
      entry = self.entry.observe(t, row)
      if entry:
        return entry
      if old and 0 < t-old[0] < 200_000_000 and old[1] > .2 >= x:
        return 'NEAR_ZERO'
    return ''
