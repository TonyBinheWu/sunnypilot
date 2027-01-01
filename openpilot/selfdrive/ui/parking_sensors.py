"""The car's own parking sensors for the picture. Only listens: nothing is asked for and nothing is sent.

The parking computer tells six zones and a level for each, no distance. Without a fresh message, or while the car has
switched its sensors off, there is no answer. That is not the same as "nothing there".
"""
import math

from opendbc.car.hyundai.spas import SPAS, checksum, sensor_zones

ADDRESS = 0x165
RAW = ADDRESS.to_bytes(4, 'little')
FRESH = .4    # s
NEWEST = 40   # CAN events (0.4 s) that are looked at after a pause


def sensor_bus(cp):
  """The bus with the parking computer of this car, None when it cannot tell this way."""
  from opendbc.car.hyundai.values import HyundaiFlags
  if cp.brand != 'hyundai' or not cp.flags & HyundaiFlags.CANFD:
    return None
  from opendbc.car.hyundai.hyundaicanfd import CanBus
  return CanBus(cp).ECAN


class ParkingSensors:
  def __init__(self, bus, receive=None):
    self.bus, self.receive = bus, receive
    self.at, self.zones = -math.inf, None

  def _events(self):
    from openpilot.cereal import messaging
    if self.receive is None:
      from openpilot.common.quiet_messaging import quiet
      sock = quiet(messaging.sub_sock, 'can', conflate=False, timeout=0)
      self.receive = lambda: messaging.drain_sock_raw(sock)
    # The newest one with this message is enough, the others are not even opened
    for raw in reversed(self.receive()[-NEWEST:]):
      if RAW in raw:
        yield messaging.log_from_bytes(raw)

  def _latest(self):
    for event in self._events():
      for message in event.can:
        if message.address == ADDRESS and message.src == self.bus:
          data = bytes(message.dat)
          if len(data) == SPAS[ADDRESS] and int.from_bytes(data[:2], 'little') == checksum(ADDRESS, data):
            return event.logMonoTime / 1e9, sensor_zones(data)
    return None

  def read(self, now):
    """[front left, middle, right, rear left, middle, right] from 0 nothing to 3 within about 30 cm, None when nothing is known."""
    latest = self._latest()
    if latest is not None:
      self.at, self.zones = latest
    return list(self.zones) if self.zones is not None and 0 <= now - self.at < FRESH else None
