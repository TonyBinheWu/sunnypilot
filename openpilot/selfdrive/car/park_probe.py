"""Finds out, in P and without any movement, whether the EV6 listens to our parking messages without a break.

The parking computer goes on sending 'standby' between our messages, 50 times a second. A computer that looks just then lets go of us: the brakes for
a moment, which can be felt in the pedal, the drive for good after about a second (Tony's EV6, 2027-01-01). So the car must leave those out. How far
our message counter has to be ahead for that nobody knows, so each distance is held for some seconds and every time somebody lets go is counted.
At the end the parking computer is asked to be quiet for a second, to know whether that would be a way as well.

Only a distance without a single break lets the car be moved by phone, see park_move.py. The Panda allows all this in P and standing only, see
opendbc/safety/safety/safety_hyundai_park_hold.h.
"""
from opendbc.car import CanData
from opendbc.car.hyundai.spas import APRK, DEFAULT, DISABLE, ENABLE, EXTENDED, RESPONSE, checksum
from openpilot.selfdrive.car.park_hold import ACTIVE, ASK, ASKS, ParkHold, ROOT, STEER, DRIVE, frame

PARAM = 'PhoneParkAhead'   # the distance that works, 0: none is known
AHEAD = 1, 2, 8, 128
HOLDS = 8.                 # s of each. The drive let go after 0.8 s, the steering after 5
SETTLES = .5               # s at the beginning that do not count
AFTER, PAUSE = 2.5, 1.3    # s until everybody is back, and that the Panda rests
REPLY, QUIET = .4, 1.      # s


def probe_frame(state, ahead):
  data = bytearray(frame(state).dat)
  data[17] = ahead
  data[:2] = checksum(DRIVE, data).to_bytes(2, 'little')
  return CanData(DRIVE, bytes(data), 0)


class ParkProbe(ParkHold):
  def __init__(self, cp, params, root=ROOT):
    super().__init__(cp, root)
    self.params = params
    self.step, self.breaks, self.asked_at, self.reply, self.quiet_at = 0, {}, 0., None, None

  def observe(self, can_list, now):
    before = dict(self.now)
    super().observe(can_list, now)
    if not self.enabled:
      return
    for _, frames in can_list:
      for address, data, bus in frames:
        if bus == 0 and address == RESPONSE and len(data) == 8 and 2 <= data[0] <= 7:
          self.reply = now, bytes(data[1:1 + data[0]])
    if self.phase == 'hold' and now - self.begun > SETTLES:
      for name, was in before.items():
        if was and not self.now[name]:
          self.breaks[name] = self.breaks.get(name, 0) + 1

  def _update(self, cs, sm, lamp, now):
    if not self.enabled:
      return []
    action = self._request(now)
    if self.phase is None:
      if action != 'start':
        return []
      self.seen = {'answers': {}, 'left': [], 'reason': None, 'stopped': None, 'tries': [], 'quiet': None, 'steps': len(AHEAD) + 1, 'ahead': 0}
      reason = self.trouble(cs, sm, lamp, now) or ('parking' if any(self.now.values()) else None)
      if reason:
        return self._end(reason, now)
      self.params.put_int_nonblocking(PARAM, 0)  # an older answer does not count any more
      self.step = 0
      self._begin(now)
    self._tell(now)
    if self.phase == 'after':
      return self._after(now)
    if self.phase.startswith('quiet'):
      return self._quiet(cs, sm, lamp, action, now)
    reason = 'stopped' if action == 'stop' else self.trouble(cs, sm, lamp, now)
    passed = now - self.begun
    if reason or passed >= ASKS + HOLDS:
      self._count(now, complete=reason is None)
      self.phase, self.ended, self.seen['stopped'] = 'after', now, reason
      return []
    self.phase = 'ask' if passed < ASKS else 'hold'
    return [probe_frame(ASK if self.phase == 'ask' else ACTIVE, AHEAD[self.step])]

  def _begin(self, now):
    self.phase, self.begun, self.breaks = 'ask', now, {}
    self.seen['answers'] = dict.fromkeys(self.now)
    self.seen['step'] = self.step + 1

  def _count(self, now, *, complete):
    silent = [name for name, at in self.seen['answers'].items() if at is None]
    gone = [name for name, answered in self.now.items() if not answered and name not in silent]
    self.seen['tries'].append({'ahead': AHEAD[self.step], 'breaks': self.breaks, 'silent': silent, 'gone': gone,
                               'clean': complete and not self.breaks and not silent and not gone and len(self.now) >= 6})

  def _after(self, now):
    self.seen['left'] = [name for name, answered in self.now.items() if answered]
    waited = now - self.ended
    if waited < PAUSE or self.seen['left'] and waited < AFTER:
      return []
    if self.seen['stopped'] or self.fault or self.seen['left']:
      return self._end(self.seen['stopped'] or ('fault' if self.fault else 'stays'), now)
    self.step += 1
    if self.step < len(AHEAD):
      self._begin(now)
      return []
    self.phase, self.asked_at, self.reply, self.seen['step'] = 'quiet_open', now, None, self.step + 1
    return [CanData(APRK, EXTENDED, 0)]

  def _said(self, prefix):
    return self.reply is not None and self.reply[0] >= self.asked_at and self.reply[1].startswith(prefix)

  def _quiet(self, cs, sm, lamp, action, now):
    """Whether the parking computer would be quiet when asked. It is asked back after a second, and goes back by itself otherwise."""
    waited, stock = now - self.asked_at, max(self.heard[STEER], self.heard[DRIVE])
    if action == 'stop' and self.phase != 'quiet_back':
      self.seen['quiet'] = 'stopped'
    elif self.phase == 'quiet_open':
      if self._said(b'\x50\x03'):
        self.phase, self.asked_at = 'quiet_ask', now
        return [CanData(APRK, DISABLE, 0)]
      if waited < REPLY:
        return []
      self.seen['quiet'] = 'refused' if self._said(b'\x7f') else 'no_answer'
    elif self.phase == 'quiet_ask':
      if waited < REPLY + QUIET and not self._said(b'\x7f'):
        return []
      self.seen['quiet'] = 'refused' if self._said(b'\x7f') else 'quiet' if now - stock > QUIET / 2 else 'goes_on'
    else:
      if waited < .3:
        return [] if self.quiet_at else self._default(now)
      if now - stock < .1 and waited > .5 or waited > 7.:
        return self._end(self._result(now - stock < .1), now)
      return []
    self.phase, self.asked_at, self.quiet_at = 'quiet_back', now, None
    return [CanData(APRK, ENABLE, 0)]

  def _default(self, now):
    if now - self.asked_at < .1:
      return []
    self.quiet_at = now
    return [CanData(APRK, DEFAULT, 0)]

  def _result(self, back):
    if not back:
      return 'stays'
    self.seen['ahead'] = next((t['ahead'] for t in self.seen['tries'] if t['clean']), 0)
    self.params.put_int_nonblocking(PARAM, self.seen['ahead'])
    return 'done' if self.seen['ahead'] else 'breaks'

