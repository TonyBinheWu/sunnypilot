"""Which satellite systems the u-blox M8 of the C3X and C4 receives.

As delivered it takes GPS, QZSS and GLONASS. Galileo is on the frequency of GPS and comes on top. Of GLONASS and BeiDou it hears only one at a time:
over Asia BeiDou has more satellites, and some that stay high, but whether the antenna of this device hears them has to be measured. So BeiDou is
tried, the satellites that the position really uses are counted, and if they are fewer than those of GLONASS usually are, the next start goes back.
The receiver forgets all of it without power.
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


def config(name):
  """UBX-CFG-GNSS (0x06 0x3E). Every system is named, so that what is not wanted is off. Flags: on, and the civil signal of L1."""
  payload = struct.pack('<BBBB', 0, 0, 0xFF, len(CHANNELS))
  for system, (reserved, most) in CHANNELS.items():
    on = system in SYSTEMS[name]
    payload += struct.pack('<BBBBI', system, reserved if on else 0, most, 0, 0x00010000 | on)
  body = b'\x06\x3e' + struct.pack('<H', len(payload)) + payload
  return b'\xb5\x62' + body + checksum(body)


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
