"""Whether the EV6 takes the parking computer's request for control from us: a test in P, as the first step towards moving it that way.

The car's own parking asks for control while it is still in P. Six messages of other computers answer within 0.15 s, seen in recordings of Tony's
EV6 on 2027-01-01, and go back when it ends. This asks the same way, holds still for a second and looks at those answers. It names no gear, no
speed and no pedal, and the Panda would not send them, see opendbc/safety/safety/safety_hyundai_park_hold.h. Each test is asked for in the cockpit.
"""
import math
import time
from pathlib import Path

from opendbc.car import CanData
from opendbc.car.hyundai.spas import SPAS, checksum
from openpilot.selfdrive.car.park_steer import ACCEPT, FRESH, HANDS, available
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

ROOT = Path('/dev/shm/carrot-park-hold')
STEER, DRIVE = 0x165, 0x16A
STANDBY, ASK, ACTIVE = 3, 4, 5
ASKS, HOLDS, AFTER = .15, 1., 2.  # s
# What answers, and the size of its message
ANSWERS = {
  'steering': (0xEA, 24, lambda d: d[5] >> 1 & 3 == 2),
  'brake': (0x175, 24, lambda d: d[17] & 6 == 4),
  'brake_hold': (0x175, 24, lambda d: d[9] >> 4 & 1 == 1),
  'f5': (0xF5, 32, lambda d: d[24] & 6 == 4),
  '60': (0x60, 32, lambda d: d[7] & 1 == 1),
  '2b5': (0x2B5, 32, lambda d: d[5] >> 6 & 1 == 1)}
SIZES = {a: size for a, size, _ in ANSWERS.values()} | SPAS


def frame(state):
  data = bytearray(SPAS[DRIVE])
  data[15] = state
  data[:2] = checksum(DRIVE, data).to_bytes(2, 'little')
  return CanData(DRIVE, bytes(data), 0)


class ParkHold:
  def __init__(self, cp, root=ROOT):
    self.enabled, self.root = available(cp), root
    self.started = time.monotonic()
    self.handled, self.read_at, self.told_at = None, 0., 0.
    self.stock, self.heard = {STEER: None, DRIVE: None}, dict.fromkeys(SIZES, -math.inf)
    self.now, self.torque, self.fault = {}, 0, False  # the answers as they are
    self.phase, self.begun, self.ended = None, 0., 0.  # ask, hold, after
    self.seen = {}

  def observe(self, can_list, now):
    if not self.enabled:
      return
    for _, frames in can_list:
      for address, data, bus in frames:
        if bus != 0 or len(data) != SIZES.get(address):
          continue
        self.heard[address] = now
        if address in SPAS:
          self.stock[address] = (data[11] >> 2 if address == STEER else data[15]) & 7
          continue
        if address == 0xEA:
          self.torque, self.fault = (int.from_bytes(data[10:12], 'little') & 0x1FFF) - 4095, bool(data[6] & 0x40 or data[18] & 0x20)
        for name, (wanted, _, answered) in ANSWERS.items():
          if address == wanted:
            self.now[name] = answered(data)
            if self.phase in ('ask', 'hold') and self.now[name] and self.seen['answers'].get(name) is None:
              self.seen['answers'][name] = round(now - self.begun, 2)

  def _request(self, now):
    if now < self.read_at:
      return None
    self.read_at = now + .1
    value = read_json(self.root / 'request.json', {})
    stamp, action = (value.get('stamp'), value.get('action')) if isinstance(value, dict) else (None, None)
    if type(stamp) is not float or stamp == self.handled or stamp < self.started or not 0 <= now - stamp < ACCEPT or action not in ('start', 'stop'):
      return None
    self.handled = stamp
    return action

  def _tell(self, now, *, force=False):
    if not force and now < self.told_at:
      return
    self.told_at = now + .1
    try:
      atomic_json(self.root / 'state.json', {'stamp': now, 'request': self.handled, 'running': self.phase is not None, 'phase': self.phase, **self.seen})
    except OSError:
      pass

  def trouble(self, cs, sm, lamp, now):
    live = all(sm.valid.get(k) is True and sm.alive.get(k) is True for k in ('carControl', 'selfdriveState'))
    checks = (
      (cs.canValid and not getattr(cs, 'canTimeout', False), 'can'),
      (now - min(self.heard.values()) < 5 * FRESH and now - min(self.heard[STEER], self.heard[DRIVE]) < FRESH, 'silent'),
      (live and not (sm['carControl'].latActive or sm['carControl'].enabled or sm['selfdriveState'].enabled), 'openpilot'),
      (str(cs.gearShifter) == 'park', 'not_park'),
      (cs.standstill and abs(cs.vEgo) < .05, 'moving'),
      (not cs.gasPressed, 'gas'),
      (not cs.seatbeltUnlatched, 'belt'),
      (not cs.doorOpen, 'door'),
      (self.stock[STEER] == STANDBY and self.stock[DRIVE] == STANDBY, 'parking'),
      (not lamp, 'lamp'),
      (not self.fault, 'fault'),
      (abs(self.torque) < HANDS, 'hands'),
    )
    return next((reason for good, reason in checks if not good), None)

  def _end(self, reason, now):
    self.phase, self.seen['reason'] = None, reason
    self._tell(now, force=True)
    from openpilot.common.swaglog import cloudlog
    cloudlog.event('park_hold_test', **self.seen)
    return []

  def update(self, cs, sm, lamp, now):
    """An error here switches the test off and never reaches the control loop."""
    try:
      return self._update(cs, sm, lamp, now)
    except Exception:
      self.enabled, self.phase = False, None
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('park hold test failed')
      return []

  def _update(self, cs, sm, lamp, now):
    if not self.enabled:
      return []
    action = self._request(now)
    if self.phase is None:
      if action != 'start':
        return []
      self.seen = {'answers': dict.fromkeys(ANSWERS), 'left': [], 'reason': None, 'stopped': None}
      # An answer that is there already says nothing
      reason = self.trouble(cs, sm, lamp, now) or ('parking' if any(self.now.values()) else None)
      if reason:
        return self._end(reason, now)
      self.phase, self.begun = 'ask', now
    elif self.phase == 'after':
      # Everything has to go back by itself, and no fault may stay
      self.seen['left'] = [name for name, answered in self.now.items() if answered]
      if now - self.ended < AFTER and not (now - self.ended > .5 and not self.seen['left'] and not self.fault):
        self._tell(now)
        return []
      return self._end(self.seen['stopped'] or ('fault' if self.fault else 'stays' if self.seen['left'] else
                                                'no_answer' if not any(self.seen['answers'].values()) else 'done'), now)
    reason = 'stopped' if action == 'stop' else self.trouble(cs, sm, lamp, now)
    passed = now - self.begun
    if reason or passed >= ASKS + HOLDS:
      self.phase, self.ended, self.seen['stopped'] = 'after', now, reason
      self._tell(now, force=True)
      return []
    self.phase = 'ask' if passed < ASKS else 'hold'
    self._tell(now)
    return [frame(ASK if self.phase == 'ask' else ACTIVE)]
