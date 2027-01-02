"""Which satellite systems the u-blox M8 of the C3X and C4 receives.

As delivered it takes GPS, QZSS and GLONASS. Galileo is on the frequency of GPS and comes on top. Of GLONASS and BeiDou it hears only one at a time:
over Asia BeiDou has more satellites, and some that stay high, but whether the antenna of this device hears them has to be measured. So BeiDou is
tried, the satellites that the position really uses are counted, and if they are fewer than those of GLONASS usually are, the next start goes back.
The receiver forgets all of it without power.

On 2027-01-02 the receiver of a C4 refused both choices as a whole. So it is asked first which systems it has, only those are named, and what it refuses
is tried again with less.
"""
import json
import os
from pathlib import Path
import struct

GPS, SBAS, GALILEO, BEIDOU, IMES, QZSS, GLONASS = range(7)
CHANNELS = {GPS: (8, 16), SBAS: (1, 3), GALILEO: (4, 8), BEIDOU: (8, 16), IMES: (0, 8), QZSS: (0, 3), GLONASS: (8, 14)}  # reserved, at most
SYSTEMS = {'beidou': (GPS, SBAS, GALILEO, BEIDOU, QZSS), 'glonass': (GPS, SBAS, GALILEO, GLONASS, QZSS)}
FILE = Path(os.environ.get('CARROT_DATA_DIR', '/data/carrot')) / 'state/gnss.json'
NAV_SAT, USED = b'\xb5\x62\x01\x35', 8
OPEN_SKY = 6      # GPS satellites in use, with fewer a look says nothing
LOOKS = 900       # three minutes
ENOUGH = 5.       # GLONASS satellites in use in 40 recorded minutes of Taiwan: 3 to 7, mean 4.8


def checksum(body):
  a = b = 0
  for value in body:
    a = (a + value) % 256
    b = (b + a) % 256
  return bytes((a, b))


def message(payload=b''):
  body = b'\x06\x3e' + struct.pack('<H', len(payload)) + payload
  return b'\xb5\x62' + body + checksum(body)


ASK = message()  # the receiver answers with what it has


def answer(data):
  """{system: (reserved, at most, flags)} of the UBX-CFG-GNSS in the data, or None."""
  at = -1
  while (at := data.find(ASK[:4], at + 1)) >= 0:
    if len(data) < at + 10:
      return None
    size = 8 + struct.unpack_from('<H', data, at + 4)[0]
    row = data[at:at + size]
    if len(row) == size == 12 + 8 * data[at + 9] and checksum(row[2:-2]) == row[-2:]:
      return {system: (reserved, most, flags) for system, reserved, most, _, flags in struct.iter_unpack('<BBBBI', row[10:-2])}
  return None


def config(name, has=None, galileo=True):
  """UBX-CFG-GNSS (0x06 0x3E). Every system of the receiver is named, so that what is not wanted is off. Flags: on, and the civil signal of L1.
  has: what the receiver answered, None without an answer."""
  rows = []
  for system, (reserved, most, *flags) in (has or CHANNELS).items():
    on = system in SYSTEMS[name] and (galileo or system != GALILEO)
    signal = flags[0] & ~1 if flags and flags[0] >> 16 else 0x00010000
    if on and not reserved:
      reserved = min(CHANNELS.get(system, (0, 0))[0], most)
    rows.append(struct.pack('<BBBBI', system, reserved if on else 0, most, 0, signal | on))
  return message(struct.pack('<BBBB', 0, 0, 0xFF, len(rows)) + b''.join(rows))


def attempts(name, has=None):
  """(name, message) to try one after the other, the best first."""
  rows = []
  for system in dict.fromkeys((name, 'glonass')):
    for galileo in (True, False):
      if has is None or (BEIDOU if system == 'beidou' else GLONASS) in has:
        rows.append((system, config(system, has, galileo)))
  return list({data: (system, data) for system, data in reversed(rows)}.values())[::-1]


def satellites(message):
  """Satellites in use per system of a whole UBX-NAV-SAT, or None."""
  if len(message) < 16 or message[:4] != NAV_SAT or checksum(message[2:-2]) != message[-2:] or len(message) != 16 + 12 * message[11]:
    return None
  used = dict.fromkeys(range(7), 0)
  for i in range(message[11]):
    system, flags = message[14 + 12 * i], struct.unpack_from('<I', message, 22 + 12 * i)[0]
    if flags & USED and system in used:
      used[system] += 1
  return used


class GnssChoice:
  def __init__(self, path=FILE):
    self.path, self.decided = Path(path), False
    self.name, self.running, self.rest, self.looks, self.sum = 'beidou', False, b'', 0, 0
    try:
      name = json.loads(self.path.read_text())['systems']
      if name in SYSTEMS:
        self.name, self.decided = name, True
    except (OSError, ValueError, KeyError, TypeError):
      pass

  def started(self, name):
    """What the receiver took, or '' when it refused."""
    self.running, self.rest, self.looks, self.sum = name == 'beidou', b'', 0, 0

  def _keep(self, name):
    self.decided = True
    self.path.parent.mkdir(parents=True, exist_ok=True)
    temporary = self.path.with_suffix('.tmp')
    temporary.write_text(json.dumps({'systems': name, 'beidou': round(self.sum / self.looks, 1)}))
    os.replace(temporary, self.path)

  def listen(self, data):
    """The bytes as they come. Returns the choice for the next start once it is made, else None."""
    if self.decided or not self.running:
      return None
    self.rest = (self.rest + data)[-4096:]
    while (at := self.rest.find(NAV_SAT)) >= 0 and len(self.rest) >= at + 6:
      size = 8 + struct.unpack_from('<H', self.rest, at + 4)[0]
      if size <= 1024 and len(self.rest) < at + size:
        return None  # the end is still to come
      used = satellites(self.rest[at:at + size]) if size <= 1024 else None
      self.rest = self.rest[at + (size if used is not None else 4):]
      if used is not None and used[GPS] >= OPEN_SKY:
        self.looks, self.sum = self.looks + 1, self.sum + used[BEIDOU]
        if self.looks >= LOOKS:
          name = 'beidou' if self.sum / self.looks >= ENOUGH else 'glonass'
          self._keep(name)
          return name
    return None
