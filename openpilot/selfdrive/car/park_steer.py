"""The steering wheel of the EV6 by the messages of its parking computer, after andy741217's park_steer.py (carrotpilot KSDV1, 8a222da6).

First step only: a test while the car stands and the driver holds the brake. The wheel turns 20 degrees to the left, 20 to the right and back, in D
and in R, to see whether the steering of this car follows and lets go. It never does anything by itself: each test is asked for in the cockpit.

The parking computer sends 0x165 all the time. Ours goes out right behind each of its frames, and the Panda checks it with what it hears itself, see
opendbc/safety/safety/safety_hyundai_park_steer.h. Its own parking does the same: state 4, some 60 ms later the steering answers with 2 in 0x0EA,
state 5 with the angle, and nothing more of it ends it.
"""
import math
import time
from pathlib import Path

from opendbc.car import CanData
from opendbc.car.hyundai.spas import SPAS, checksum
from opendbc.car.hyundai.values import HyundaiSafetyFlags
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

ROOT = Path('/dev/shm/carrot-park-steer')
ACCEPT = .6                   # s that a request may wait
MESSAGE, WHEEL, MDPS = 0x165, 0x125, 0xEA
STANDBY, ASK, STEER = 3, 4, 5
AGREED = 2                    # of 0x0EA
ASK_TIME, MIN_ASK = .6, .06   # s
WAY = ((20., .5), (-20., .5), (0., .3))  # degrees from the start, and s to stay there
RATE = 20.                    # degrees a second
MOST_START = 300.             # degrees of the wheel where the test may begin
HANDS, HANDS_TIME = 350, .2   # of the driver's torque, s. The Panda lets go at 600 at once
LAG, LAG_TIME = 8., .5        # degrees that it may be behind, s
PAUSE, AGAIN, AGAIN_TIME = .1, 6, 5.  # s before asking again, and how often in how many s until it is given up
FRESH = .1


def available(cp):
  return cp.carFingerprint == 'KIA_EV6' and not cp.passive and any(c.safetyParam & HyundaiSafetyFlags.CANFD_PARK_STEER for c in cp.safetyConfigs)


def frame(state, angle):
  data = bytearray(SPAS[MESSAGE])
  data[11] = state << 2
  data[12:14] = round(angle * 10).to_bytes(2, 'little', signed=True)
  data[:2] = checksum(MESSAGE, data).to_bytes(2, 'little')
  return CanData(MESSAGE, bytes(data), 0)


class ParkSteer:
  def __init__(self, cp, root=ROOT):
    self.enabled, self.root = available(cp), root
    self.started = time.monotonic()
    self.handled = None       # stamp of the last request
    self.read_at = self.told_at = 0.
    self.wheel, self.mdps, self.stock = (0., -math.inf), (0, 0, False, -math.inf), (None, -math.inf)  # the last one is when it was heard
    self.phase = None         # ask, steer, pause
    self.begun = self.since = self.last = self.start = self.wanted = self.step_end = 0.
    self.step, self.drops, self.asked = 0, [], False
    self.hands = self.behind = None
    self.seen = {}

  def observe(self, can_list, now):
    if not self.enabled:
      return
    for _, frames in can_list:
      for address, data, bus in frames:
        if bus != 0 or address not in (WHEEL, MDPS, MESSAGE):
          continue
        if address == WHEEL and len(data) == 16:
          self.wheel = int.from_bytes(data[3:5], 'little', signed=True) / 10, now
        elif address == MDPS and len(data) == 24:
          self.mdps = (data[5] >> 1 & 3, (int.from_bytes(data[10:12], 'little') & 0x1FFF) - 4095,
                       bool(data[6] & 0x40 or data[18] & 0x20), now)
        elif address == MESSAGE and len(data) == 24:
          self.stock = data[11] >> 2 & 7, now

  def _request(self, now):
    """'start', 'stop' or None, each request once"""
    if now < self.read_at:
      return None
    self.read_at = now + .1
    value = read_json(self.root / 'request.json', {})
    stamp, action = (value.get('stamp'), value.get('action')) if isinstance(value, dict) else (None, None)
    if type(stamp) is not float or stamp == self.handled or stamp < self.started or not 0 <= now - stamp < ACCEPT or action not in ('start', 'stop'):
      return None
    self.handled = stamp
    return action

  def _tell(self, now, reason=None, *, force=False):
    if not force and now < self.told_at:
      return
    self.told_at = now + .1
    try:
      atomic_json(self.root / 'state.json', {'stamp': now, 'request': self.handled, 'running': self.phase is not None, 'phase': self.phase,
                                             'reason': reason,
                                             'step': self.step, **{k: round(v, 1) if isinstance(v, float) else v for k, v in self.seen.items()}})
    except OSError:
      pass

  def trouble(self, cs, sm, lamp, now):
    """Why the wheel must not be turned now, None when it may"""
    answer, torque, fault, heard = self.mdps
    self.hands = None if abs(torque) < HANDS else self.hands if self.hands is not None else now
    live = all(sm.valid.get(k) is True and sm.alive.get(k) is True for k in ('carControl', 'selfdriveState'))
    checks = (
      (cs.canValid and not getattr(cs, 'canTimeout', False), 'can'),
      (now - min(self.wheel[1], heard, self.stock[1]) < FRESH, 'silent'),
      (live and not (sm['carControl'].latActive or sm['carControl'].enabled or sm['selfdriveState'].enabled), 'openpilot'),
      (str(cs.gearShifter) in ('drive', 'reverse'), 'gear'),
      (cs.standstill and abs(cs.vEgo) < .05, 'moving'),
      (cs.brakePressed, 'brake'),
      (not cs.gasPressed, 'gas'),
      (not cs.seatbeltUnlatched, 'belt'),
      (not cs.doorOpen, 'door'),
      (self.stock[0] == STANDBY, 'parking'),
      (not lamp, 'lamp'),
      (not fault, 'fault'),
      (self.hands is None or now - self.hands <= HANDS_TIME, 'hands'),
    )
    return next((reason for good, reason in checks if not good), None)

  def _end(self, reason, now):
    self.phase = None
    self._tell(now, reason, force=True)
    from openpilot.common.swaglog import cloudlog
    cloudlog.event('park_steer_test', reason=reason, **self.seen)
    return []

  def update(self, cs, sm, lamp, now):
    """An error here switches the test off and never reaches the control loop."""
    try:
      return self._update(cs, sm, lamp, now)
    except Exception:
      self.enabled, self.phase = False, None
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('park steer test failed')
      return []

  def _update(self, cs, sm, lamp, now):
    """lamp: whether a turn signal is on or wanted, it uses the same message. Returns what to send."""
    if not self.enabled:
      return []
    action = self._request(now)
    if self.phase is None and action != 'start':
      return []
    angle = self.wheel[0]
    dt, self.last = min(max(now - self.last, 0.), .02), now
    if self.phase is None:
      self.seen = {'gear': str(cs.gearShifter), 'start': angle, 'left': 0., 'right': 0., 'drops': 0, 'seconds': 0.}
      self.step, self.drops, self.asked, self.hands, self.behind, self.begun = 0, [], False, None, None, now
      reason = self.trouble(cs, sm, lamp, now) or ('turned' if abs(angle) > MOST_START else None)
      if reason:
        return self._end(reason, now)
      self.start, self.phase, self.since = angle, 'ask', now
    elif action == 'stop':
      return self._end('stopped', now)
    self.seen['left'], self.seen['right'] = max(self.seen['left'], angle - self.start), max(self.seen['right'], self.start - angle)
    self.seen['seconds'] = now - self.begun
    reason = self.trouble(cs, sm, lamp, now) or ('gear' if str(cs.gearShifter) != self.seen['gear'] else None)
    if reason:
      return self._end(reason, now)
    sends = self._turn(angle, dt, now)
    if self.phase is not None:
      self._tell(now)
    return sends

  def _turn(self, angle, dt, now):
    agreed = self.mdps[0] == AGREED
    if self.phase == 'pause':
      if now - self.since < PAUSE:
        return []
      self.phase, self.since = 'ask', now
    if self.phase == 'ask':
      if agreed and now - self.since >= MIN_ASK:
        self.phase, self.wanted, self.behind, self.step_end, self.asked = 'steer', angle, None, 0., True
      elif now - self.since > ASK_TIME:
        return self._end('let_go' if self.asked else 'no_answer', now)
      else:
        return [frame(ASK, angle)]
    elif not agreed:
      self.drops = [t for t in self.drops if now - t < AGAIN_TIME] + [now]
      self.seen['drops'] += 1
      if len(self.drops) >= AGAIN:
        return self._end('let_go', now)
      self.phase, self.since = 'pause', now
      return []
    target, stay = self.start + WAY[self.step][0], WAY[self.step][1]
    self.wanted += min(max(target - self.wanted, -RATE * dt), RATE * dt)
    self.behind = None if abs(self.wanted - angle) < LAG else self.behind if self.behind is not None else now
    if self.behind is not None and now - self.behind > LAG_TIME:
      return self._end('not_following', now)
    if self.wanted == target:
      self.step_end = self.step_end or now
      if now - self.step_end >= stay:
        self.step, self.step_end = self.step + 1, 0.
        if self.step == len(WAY):
          self.step -= 1
          return self._end('done', now)
    return [frame(STEER, self.wanted)]
