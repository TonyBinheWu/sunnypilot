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


YAW, YAW_RAW = 0x4A, (0x4A).to_bytes(4, 'little')
YAW_SCALE = .985      # it tells 2 % more than the gyroscope of the device in recordings, and nobody knows which one is right
SETTLED, ENOUGH = .3, 20  # s of standing before its zero is learned, and how many messages that takes


class CanFeed:
  """One subscription for everything here. Call read() once a round, the readers look at what came."""
  def __init__(self, receive=None):
    self.receive, self.raws = receive, []

  def read(self):
    if self.receive is None:
      from openpilot.cereal import messaging
      from openpilot.common.quiet_messaging import quiet
      sock = quiet(messaging.sub_sock, 'can', conflate=False, timeout=0)
      self.receive = lambda: messaging.drain_sock_raw(sock)
    self.raws = self.receive()
    return self.raws


class YawSensor:
  """How far the car has turned, by its own yaw rate sensor in 0x4A, found by andy741217. In 15 slow turns of an EV6 it was 1.4 degrees off the
  gyroscope of the device on average, the steering angle 6. Its zero is learned while the car stands."""
  def __init__(self, bus):
    self.bus, self.at, self.rate = bus, None, 0.
    self.zero, self.count, self.stood = 0., 0, None

  def turned(self, raws, standing):
    """rad to the left since the last call, None while it is not known"""
    from openpilot.cereal import messaging
    total, heard = 0., False
    for raw in raws:
      if YAW_RAW not in raw:
        continue
      event = messaging.log_from_bytes(raw)
      for message in event.can:
        if message.address != YAW or message.src != self.bus:
          continue
        data = bytes(message.dat)
        if len(data) != 32 or int.from_bytes(data[:2], 'little') != checksum(YAW, data):
          continue
        now, rate = event.logMonoTime / 1e9, math.radians(int.from_bytes(data[8:10], 'little') * .005 - 163.84)
        step = now - self.at if self.at is not None else 1.
        if not 0 <= step < .1:
          self.stood = None
        elif standing:
          self.stood = now if self.stood is None else self.stood
          if now - self.stood >= SETTLED and abs(rate) < .05:
            self.count = min(self.count + 1, 100)
            self.zero += (rate - self.zero) / self.count
        else:
          self.stood = None
          total += ((rate + self.rate) / 2 - self.zero) * step
        heard |= 0 <= step < .1
        self.at, self.rate = now, rate
    return total * YAW_SCALE if heard and self.count >= ENOUGH else None
