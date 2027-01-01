"""The next turn of our own route (navd) on the turn page of the EV6's cluster. Display only.

The head unit tells the cluster the same over its multimedia bus, layouts after JacobPantuso/numen-docs, docs/cluster-and-hud.md (MIT), and recordings
of a built-in navigation. We are on another bus, where nobody was heard to use these addresses in 243 segments of an EV6. Whether the cluster
takes them from here is not known yet: if it does not, nothing is shown and nothing else changes.

0x4CC arrow and distance, 0x63E distances to this turn and the one after it, 0x640 bar of the last 400 m, 0x4E8 distance and time to the destination.
"""
import math
import time

from opendbc.car import CanData
from openpilot.selfdrive.car.park_steer import available

FRESH = 3.             # s without a word of navd until the page is cleared
EVERY, CLEAR = .2, 1.  # s between two rounds as the head unit does, and for how long the page is cleared
NEAR = 400             # m: the turn with its arrow, before that only its kind
# modifier: (arrow in steps of 7.5 degrees clockwise, kind)
ARROWS = {'straight': (0x00, 0x41), 'slight right': (0x03, 0x42), 'right': (0x0C, 0x43), 'sharp right': (0x12, 0x44),
          'sharp left': (0x1E, 0x45), 'left': (0x24, 0x46), 'slight left': (0x2D, 0x47)}
UTURN, DESTINATION = 0x48, 0x70
NONE = tuple(bytes.fromhex(x) for x in ('0800000000000300', 'FFFFFFFFFFFFFFFF', 'FFFFFF00FFFFFF00', 'FFFFFF00FFFFFF00'))


def distance(metres):
  """number, tenths, unit: 0 metres in tens, 1 kilometres"""
  tens = round(metres / 10) * 10
  if tens < 1000:
    return tens, 0, 0
  tenths = min(round(metres / 100), 99999)
  return tenths // 10, tenths % 10, 1


def page(kind, modifier, metres, after=None, left=None, seconds=0., clock=None):
  """The four messages. after: metres to the turn after this one. left, seconds: to the destination"""
  far, tenths, unit = distance(metres)
  low, turn = far.to_bytes(2, 'little'), ARROWS.get(modifier)
  code = DESTINATION if kind == 'arrive' else UTURN if modifier == 'uturn' else (turn or ARROWS['straight'])[1]
  if metres <= NEAR and turn is not None and kind != 'arrive':
    arrow, maneuver = turn[0], bytes((0x0D, 0, 0, turn[0])) + low + bytes(2)
  else:
    arrow, maneuver = None, bytes((code, 0, 0, 0xFF)) + low + bytes((0xF0 | unit, tenths << 4))
  if after is None:
    second, second_unit = b'\xFF\xFF', 0xF0
  else:
    n, t, u = distance(after)
    second, second_unit = n.to_bytes(2, 'little'), u << 4 | t
  bar = min(max(math.ceil(metres / 40), 1), 10) * 10 if metres <= NEAR else 0
  end = NONE[3]
  if left is not None:
    n, t, u = distance(left)
    there = time.localtime((time.time() if clock is None else clock) + seconds)  # noqa: TID251
    end = bytes((t << 4 | u, there.tm_hour, there.tm_min, 0x3F if arrow is None else (arrow - 1) % 48)) + n.to_bytes(2, 'little') + bytes((0x50, 0))
  return maneuver, bytes((tenths << 4 | unit, second_unit)) + low + second + b'\xFF\xFF', NONE[2][:7] + bytes((bar,)), end


class ClusterTurn:
  def __init__(self, cp):
    self.enabled = available(cp)  # as the Panda, see hyundai_canfd_init
    self.sent_at = self.shown_at = -math.inf

  def update(self, sm, speed, now):
    """What to send now. now: time.monotonic(). An error ends it and never reaches the control loop."""
    if not self.enabled or now - self.sent_at < EVERY - .005:
      return []
    try:
      data = self._page(sm, speed, now)
      if data is not None:
        self.shown_at = now
      elif now - self.shown_at < CLEAR:
        data = NONE
      else:
        return []
      self.sent_at = now
      return [CanData(address, d, 0) for address, d in zip((0x4CC, 0x63E, 0x640, 0x4E8), data, strict=True)]
    except Exception:
      self.enabled = False
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('turn page of the cluster')
      return []

  @staticmethod
  def _page(sm, speed, now):
    age = now - sm.recv_time['navInstruction']
    if not sm.valid['navInstruction'] or not 0 <= age < FRESH:
      return None
    nav = sm['navInstruction']
    values = nav.maneuverDistance, nav.distanceRemaining, nav.timeRemaining
    if not nav.maneuverType or not all(math.isfinite(v) for v in values):
      return None
    gone = max(speed, 0.) * age  # navd speaks once a second
    metres, left = (max(v - gone, 0.) for v in values[:2])
    after = next((m.distance - gone for m in nav.allManeuvers if math.isfinite(m.distance) and m.distance > nav.maneuverDistance + 1.), None)
    return page(nav.maneuverType, nav.maneuverModifier, metres, after, left, max(values[2], 0.))
