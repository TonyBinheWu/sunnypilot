"""Door locks, doors, tailgate and mirrors of the EV6, as its own messages tell them. Only listens.

Found with the page 車身動作錄製 in Tony's EV6 on 2027-01-02 and compared with three older drives. The windows are not on this bus.
What is written to FILE is for showing. Nothing that drives the car reads it. Once the car is off nothing comes any more, the stamp tells how old it is.
"""
from pathlib import Path
import time

from openpilot.selfdrive.carrot.bluetooth.model import atomic_json

FILE = Path('/dev/shm/carrot-body-state.json')
CARS = ('KIA_EV6',)
SIZES = {0x401: 8, 0x411: 8, 0x414: 8, 0x3A6: 8}
DOORS = {'fl': 24, 'fr': 34, 'rl': 52, 'rr': 56}  # the driver sits on the left
STALE = 3.   # s without a message: unknown
ASLEEP = 1.  # s without any of them: the car is off. The last state stays as it was, with the time of the last message
EVERY = 1.


def bit(value, at):
  return value >> at & 1 == 1


def read(heard):
  """{address: message as a number, or None} -> what it means. None: not known."""
  locks, gate, motor, mirror = (heard.get(a) for a in (0x411, 0x414, 0x3A6, 0x401))
  return {
    'locked': None if locks is None or gate is None else not (any(bit(locks, at) for at in (22, 28, 30)) or bit(gate, 37)),
    'tailgate': None if gate is None else 'moving' if motor is not None and bit(motor, 38) else 'open' if bit(gate, 20) else 'closed',
    'mirrors': None if mirror is None or bit(mirror, 18) == bit(mirror, 20) else 'folded' if bit(mirror, 18) else 'open',
    'doors': {name: None if locks is None else bit(locks, at) for name, at in DOORS.items()}}


class BodyState:
  def __init__(self, cp, file=FILE, clock=None):
    self.enabled, self.car, self.file = cp.carFingerprint in CARS, str(cp.carFingerprint), file
    self.clock = clock or (lambda: time.clock_gettime(time.CLOCK_BOOTTIME))
    self.heard, self.at, self.value, self.told = {}, {}, read({}), 0.
    if not self.enabled:
      file.unlink(missing_ok=True)

  def observe(self, can_list, now):
    if not self.enabled:
      return
    try:
      for _, frames in can_list:
        for address, data, bus in frames:
          if address in SIZES and bus == 0 and len(data) == SIZES[address]:
            self.heard[address], self.at[address] = int.from_bytes(data, 'little'), now
      newest = max(self.at.values(), default=None)
      if newest is None or now - newest > ASLEEP:
        return
      value = read({a: v for a, v in self.heard.items() if now - self.at[a] < STALE})
      if value != self.value or now - self.told >= EVERY:
        self.value, self.told = value, now
        atomic_json(self.file, {'stamp': self.clock() - (now - newest), 'car': self.car, **value}, 0o644)
    except OSError:
      self.told = now
    except Exception:
      self.enabled = False  # never the car's process
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('body state failed')
