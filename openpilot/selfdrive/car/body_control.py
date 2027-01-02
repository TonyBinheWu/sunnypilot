"""Locks, unlocks and moves the tailgate of the EV6 by asking its body computer, in P and standing only.

The requests are those of OVMS for the Niro EV and the Kona (MIT, vehicle_kianiroev). In the EV6 nobody has tried them yet, so this is only offered
after that computer has answered a read request at the start of the car, and it tells what came of it: what the computer said, and whether the car's
own messages then show the change. The Panda lets out exactly these requests, see opendbc/safety/safety/safety_hyundai_body.h.
"""
import time
from pathlib import Path

from opendbc.car import CanData
from opendbc.car.hyundai.values import HyundaiSafetyFlags
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

ROOT = Path('/dev/shm/carrot-body-control')
PARAM = 'CanfdBodyControl'
REQUEST, RESPONSE = 0x770, 0x778
OPEN, CLOSE = bytes.fromhex('0210030000000000'), bytes.fromhex('0210010000000000')
ACTIONS = {'lock': 0x10, 'unlock': 0x11, 'tailgate': 0x09}
ACCEPT = .6                 # s that a request may wait
REPLY, PENDING, LATEST = .4, 2., 3.5
HELD = .5                   # s, as long as a press of the button
SHOWS = {'lock': 2., 'unlock': 2., 'tailgate': 3.}  # s until the car has to show it
AGAIN = 2.1                 # s, the Panda allows no less


def available(cp):
  return (cp.carFingerprint == 'KIA_EV6' and not cp.passive and len(cp.safetyConfigs) > 0 and
          bool(cp.safetyConfigs[-1].safetyParam & HyundaiSafetyFlags.CANFD_BODY) and bool(cp.safetyConfigs[-1].safetyParam & HyundaiSafetyFlags.EV_GAS))


def command(action, on):
  return bytes((4, 0x2F, 0xBC, ACTIONS[action], 3 if on else 0, 0, 0, 0))


class BodyControl:
  def __init__(self, cp, state, root=ROOT):
    self.enabled, self.state, self.root = available(cp), state, root
    self.started = time.monotonic()
    self.handled, self.read_at, self.told_at = None, 0., 0.
    self.phase, self.opened, self.wait, self.reply = None, -AGAIN, 0., None  # open, act, held, shows
    self.action, self.before, self.seen = None, None, {}

  def observe(self, can_list, now):
    if self.phase is None:
      return
    for _, frames in can_list:
      for address, data, bus in frames:
        if bus != 0 or address != RESPONSE or len(data) != 8 or not 2 <= data[0] <= 7:
          continue
        said = bytes(data[1:1 + data[0]])
        if len(self.seen['said']) < 8:
          self.seen['said'].append(said.hex())
        if said[0] == 0x7F and len(said) == 3 and said[2] == 0x78:
          self.wait = now + PENDING  # please wait
        else:
          self.reply = said

  def _request(self, now):
    if now < self.read_at:
      return None
    self.read_at = now + .1
    value = read_json(self.root / 'request.json', {})
    stamp, action = (value.get('stamp'), value.get('action')) if isinstance(value, dict) else (None, None)
    if type(stamp) is not float or stamp == self.handled or stamp < self.started or not 0 <= now - stamp < ACCEPT or action not in ACTIONS:
      return None
    self.handled = stamp
    return action

  def _tell(self, now, *, force=False):
    if not force and now < self.told_at:
      return
    self.told_at = now + .1
    try:
      atomic_json(self.root / 'state.json', {'stamp': now, 'request': self.handled, 'running': self.phase is not None, 'action': self.action, **self.seen})
    except OSError:
      pass

  @staticmethod
  def trouble(cs, sm):
    live = all(sm.valid.get(k) is True and sm.alive.get(k) is True for k in ('carControl', 'selfdriveState'))
    checks = (
      (cs.canValid and not getattr(cs, 'canTimeout', False), 'can'),
      (str(cs.gearShifter) == 'park', 'not_park'),
      (cs.standstill and abs(cs.vEgo) < .05 and not cs.gasPressed, 'moving'),
      (live and not (sm['carControl'].latActive or sm['carControl'].enabled or sm['selfdriveState'].enabled), 'openpilot'))
    return next((reason for good, reason in checks if not good), None)

  def _shown(self):
    """Whether the car shows what was asked for."""
    if self.action == 'tailgate':
      return self.state.value['tailgate'] not in (None, self.before)
    return self.state.value['locked'] is (self.action == 'lock')

  def _end(self, reason, now, sends=()):
    self.phase, self.seen['reason'] = None, reason
    self._tell(now, force=True)
    from openpilot.common.swaglog import cloudlog
    cloudlog.event('body_control', action=self.action, **self.seen)
    return [CanData(REQUEST, data, 0) for data in sends]

  def _ask(self, phase, data, now):
    self.phase, self.reply, self.wait, self.seen['phase'] = phase, None, now + REPLY, phase
    self._tell(now, force=True)
    return [CanData(REQUEST, data, 0)]

  def update(self, cs, sm, now):
    """An error here switches it off and never reaches the control loop."""
    try:
      return self._update(cs, sm, now) if self.enabled else []
    except Exception:
      self.enabled, self.phase = False, None
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('body control failed')
      return []

  def _update(self, cs, sm, now):
    action = self._request(now)
    if self.phase is None:
      if action is None:
        return []
      self.action, self.before, self.seen = action, self.state.value['tailgate'], {'phase': None, 'reason': None, 'said': []}
      reason = self.trouble(cs, sm) or ('too_soon' if now - self.opened < AGAIN else None)
      if reason:
        return self._end(reason, now)
      self.opened = now
      return self._ask('open', OPEN, now)
    self._tell(now)
    off = command(self.action, False)
    if reason := self.trouble(cs, sm):
      return self._end(reason, now, (CLOSE,) if self.phase == 'open' else (off, CLOSE))
    if self.phase in ('open', 'act'):
      wanted = b'\x50\x03' if self.phase == 'open' else bytes((0x6F, 0xBC, ACTIONS[self.action]))
      if self.reply is not None:
        if not self.reply.startswith(wanted):
          return self._end('refused', now, (CLOSE,))
        if self.phase == 'open':
          return self._ask('act', command(self.action, True), now)
        self.phase, self.wait, self.seen['phase'] = 'held', now + HELD, 'held'
      elif now >= self.wait or now - self.opened > LATEST:
        return self._end('no_answer', now, (CLOSE,) if self.phase == 'open' else (off, CLOSE))
      return []
    if self.phase == 'held':
      if now < self.wait:
        return []
      sends = self._ask('shows', off, now)
      self.wait = now + SHOWS[self.action]
      return sends
    if self._shown():
      return self._end('done', now, (CLOSE,))
    return [] if now < self.wait else self._end('no_change', now, (CLOSE,))
