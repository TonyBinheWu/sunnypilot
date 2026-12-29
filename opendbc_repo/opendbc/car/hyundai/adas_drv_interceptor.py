"""Wire protocol of sunnypilot's ADAS Driving ECU interceptor for CAN FD cars with HDA II.

The interceptor is a second device between the ADAS Driving ECU and the car. With camera SCC wiring at the ADAS ECU our own Panda is
there already and does its work, see hda_freeway in hyundaicanfd.py. The ECU stays alive behind it (radar, emergency
functions, navigation) while its steering and, with our speed control, its SCC_CONTROL are diverted to the A-CAN. With the plain LKA
harness that takes the second device: the E-CAN of the ECU does not pass through our relay.

Protocol by Haibin Wen and DevTekVE (sunnypilot/opendbc, hkg-adas-ecu-drv-interceptor-sim-new, MIT).

Connected are the detection and the request. The request goes out on HDA II cars with our speed control, whether or not an
interceptor answers. There we send steering and SCC_CONTROL ourselves, so nothing it diverts is left without a sender. With stock
speed control we would not steer in place of the ECU, hence no request. Panda allows exactly this one request.

The ECU is still silenced by diagnostics as before. The takeover frames below are not sent yet, they need the ECU alive.
"""
from dataclasses import dataclass

HEARTBEAT = 0x1258       # interceptor -> us, A-CAN, 64 bytes
REQUEST = 0x1256         # us -> interceptor, A-CAN, 8 bytes
SAFETY_MODE = 5
PROTOCOL_VERSION = 1
STEERING = 0x03          # FEATURE_1 and FEATURE_2
NAVIGATION = 0x4C        # NAV_SEGMENT, NAV_SEGMENT_UPDATE and NAV_PROFILE, only with our speed control
ALIVE_NS = 100_000_000

LFA_PRESS_FRAMES = 2     # 20 ms
LFA_PRESS_PERIOD = 50    # 0.5 s
CLUSTER_FRESH_FRAMES = 15  # 150 ms
STEER_FRESH_FRAMES = 3
RESUME_FRAMES = 2


def _bits(data, start, size):
  return (int.from_bytes(data, "little") >> start) & ((1 << size) - 1)


def _set(data, start, size, value):
  bits = int.from_bytes(data, "little")
  mask = ((1 << size) - 1) << start
  data[:] = ((bits & ~mask) | ((int(value) << start) & mask)).to_bytes(len(data), "little")


def _checksum(address, data):
  from opendbc.car.hyundai.hyundaicanfd import hkg_can_fd_checksum
  return hkg_can_fd_checksum(address, None, data)


def valid(address, data, size):
  return len(data) == size and int.from_bytes(data[:2], "little") == _checksum(address, bytearray(data))


def _finish(address, data, counter):
  data[2] = counter & 0xFF
  data[:2] = _checksum(address, data).to_bytes(2, "little")
  return bytes(data)


_seen_flags = None


def requested(CP):
  global _seen_flags
  from opendbc.car.hyundai.values import HyundaiExtFlags, HyundaiFlags
  if not (CP.flags & HyundaiFlags.CANFD_HDA2 and CP.openpilotLongitudinalControl):
    return False
  # Camera SCC wiring need not connect the A-CAN. Sending there without a listener would only make bus errors.
  if _seen_flags is None:
    _seen_flags = int(HyundaiExtFlags.RADAR_GROUP1 | HyundaiExtFlags.RADAR_GROUP3 | HyundaiExtFlags.CORNER_RADAR_OBJECTS_235 | HyundaiExtFlags.CORNER_180_ACAN)
  return not CP.flags & HyundaiFlags.CAMERA_SCC or bool(CP.extFlags & _seen_flags)


def features(longitudinal):
  return STEERING | (NAVIGATION if longitudinal else 0)


def request(counter, longitudinal):
  data = bytearray(8)
  data[3:5] = SAFETY_MODE.to_bytes(2, "big")
  data[5:7] = PROTOCOL_VERSION.to_bytes(2, "big")
  data[7] = features(longitudinal)
  return _finish(REQUEST, data, counter)


@dataclass(frozen=True)
class Heartbeat:
  counter: int
  mode: int
  version: int
  features: int
  heard_us: int


def decode_heartbeat(data):
  if not valid(HEARTBEAT, data, 64):
    return None
  return Heartbeat(data[2], int.from_bytes(data[3:5], "big"), int.from_bytes(data[5:7], "big"), _bits(data, 480, 7), _bits(data, 56, 2))


class InterceptorLink:
  """present: heartbeats with an advancing counter arrive. active: it also confirms the mode, version and features we need."""
  def __init__(self, longitudinal):
    self.wanted = features(longitudinal)
    self.last, self.stamp, self.present_at = None, 0, None

  def observe(self, data, stamp):
    beat = decode_heartbeat(data)
    if beat is None:
      return
    advanced = self.last is not None and 0 < (beat.counter - self.last.counter) % 256 < 128 and 0 < stamp - self.stamp <= ALIVE_NS
    self.last, self.stamp, self.present_at = beat, stamp, stamp if advanced else None

  def present(self, now):
    return self.present_at is not None and 0 <= now - self.present_at <= ALIVE_NS

  def active(self, now):
    return self.present(now) and (self.last.mode, self.last.version, self.last.features) == (SAFETY_MODE, PROTOCOL_VERSION, self.wanted)


def stock_emergency(lfa, lfa_alt=None):
  """(warning or evasive steering of the ECU, the ECU steers) from its diverted LFA and, on angle cars, LFA_ALT."""
  warning = bool(_bits(lfa, 57, 3) or _bits(lfa, 64, 1) or _bits(lfa, 68, 2) or _bits(lfa, 90, 3) == 3 or _bits(lfa, 93, 1) or _bits(lfa, 101, 1))
  if lfa_alt is None:
    return warning, _bits(lfa, 52, 2) != 0
  evasive = bool(_bits(lfa_alt, 56, 2) or _bits(lfa_alt, 64, 8))
  return warning or evasive, evasive or _bits(lfa_alt, 28, 4) == 2


class StockSteering:
  """While the ECU steers in an emergency its own frames pass and ours stop. Afterwards ours begin again from the measured state."""
  def __init__(self):
    self.age, self.resume, self.passthrough = STEER_FRESH_FRAMES, 0, False

  def update(self, emergency, steering, fresh):
    self.age = 0 if fresh else self.age + 1
    self.passthrough = bool(emergency and steering and self.age < STEER_FRESH_FRAMES)
    if self.passthrough:
      self.resume = RESUME_FRAMES
      return False
    start_over = self.resume > 0
    self.resume = max(0, self.resume - 1)
    return start_over


class LfaButton:
  """The ECU has to have its own lane following on. Press the button until its cluster frame shows the icon once."""
  def __init__(self):
    self.on, self.frame, self.counter, self.heard = False, 0, None, -CLUSTER_FRESH_FRAMES

  def update(self, counter, icon):
    self.frame += 1
    if counter != self.counter:
      if None not in (counter, self.counter):
        self.heard = self.frame
      self.counter = counter
    fresh = self.frame - self.heard < CLUSTER_FRESH_FRAMES
    self.on = self.on or (fresh and bool(icon))
    return fresh and not self.on and self.frame % LFA_PRESS_PERIOD < LFA_PRESS_FRAMES


def camera_frame(address, stock, counter, press, active, torque):
  """0x50 or 0x110 to the ECU: the camera's frame with our torque and the button."""
  data = bytearray(stock)
  _set(data, 41, 11, torque + 1024)
  _set(data, 52, 2, active)
  _set(data, 56, 1, press)
  return _finish(address, data, counter)


def steering_frame(stock, counter, press, active, torque, icon):
  """0x12A to the car in place of the ECU's. Its warnings other than those of our own steering stay."""
  data = bytearray(stock)
  for start, size, value in ((38, 3, 2 if icon else 1), (41, 11, torque + 1024), (52, 2, active), (54, 2, 0), (56, 1, press), (60, 4, 0),
                             (34, 2, 0), (36, 2, 0), (101, 1, 0), (104, 8, 100)):
    _set(data, start, size, value)
  return _finish(0x12A, data, counter)


def neighbor_frame(stock, counter, lane_change, active, hidden=()):
  """0x1EA with the ECU's neighbours. hidden: 'LF' or 'RF', the car that has already become our lead."""
  data = bytearray(stock)
  for side in hidden:
    distance, lateral, status = {"LF": (46, 64, 72), "RF": (75, 88, 96)}[side]
    _set(data, distance, 13, 0)
    _set(data, lateral, 8, 0)
    _set(data, status, 1, 0)
  _set(data, 26, 3, lane_change)
  _set(data, 32, 3, active)
  return _finish(0x1EA, data, counter)
