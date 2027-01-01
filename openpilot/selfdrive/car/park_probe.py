"""Finds out, in P and without any movement, whether the EV6's parking computer can be asked to be quiet.

It sends 'standby' 50 times a second, in between whatever we send. The computers of the car take that for the end now and then: the brakes for a
moment, the drive for good after about a second. Putting our counter further ahead did not help (Tony's EV6, 2027-01-01). Driving works because the
camera's messages are held back by our harness. The parking computer is not behind it, so it has to be quiet itself while the phone moves the car.

Nothing else is asked for here: no control, no steering, no brake. A diagnostic session is opened, then the computer is asked to send nothing, in two
ways one after the other, and for less than a second. 'Please wait' is no refusal. What it answered is told word for word. The Panda allows this in P
and standing only, and the computer comes back by itself 5 s after our last word, see opendbc/safety/safety/safety_hyundai_park_hold.h.
"""
from opendbc.car import CanData
from opendbc.car.hyundai.spas import APRK, DEFAULT, DISABLE, ENABLE, EXTENDED, RESPONSE
from openpilot.selfdrive.car.park_hold import DRIVE, STEER, ParkHold, ROOT

PARAM = 'PhoneParkAhead'   # how far our counter is ahead while the phone moves the car. 0: moving from P is locked
AHEAD = 1, 2, 8, 128
SEND_ONLY = bytes.fromhex('0328010100000000')  # it goes on listening and only sends nothing
WAYS = (('all', DISABLE), ('send', SEND_ONLY))
REPLY, PENDING, LATEST = .4, 2., 3.5  # s for an answer, after a 'please wait', and for the last request: the session ends by itself after 5
QUIET, SILENT = .6, .3     # s that it stays quiet, and without a message of it that count as quiet
AGAIN = 20.5               # s from one session to the next, the Panda allows no less
BACK = 7.                  # s until its messages have to be back


class ParkProbe(ParkHold):
  def __init__(self, cp, params, root=ROOT):
    super().__init__(cp, root)
    self.params = params
    self.opened, self.asked_at, self.wait = -AGAIN, 0., 0.
    self.reply, self.way, self.told_default = None, 0, False

  def observe(self, can_list, now):
    super().observe(can_list, now)
    if not self.enabled or self.phase is None:
      return
    for _, frames in can_list:
      for address, data, bus in frames:
        if bus != 0 or address != RESPONSE or len(data) != 8 or not 2 <= data[0] <= 7:
          continue
        said = bytes(data[1:1 + data[0]])
        if len(self.seen['said']) < 12:
          self.seen['said'].append(said.hex())
        if said[0] == 0x7F and len(said) == 3 and said[2] == 0x78:
          self.wait = now + PENDING  # please wait
        else:
          self.reply = said

  def _update(self, cs, sm, lamp, now):
    if not self.enabled:
      return []
    action = self._request(now)
    if self.phase is None:
      if action != 'start':
        return []
      self.seen = {'reason': None, 'stopped': None, 'said': [], 'quiet': None, 'way': None, 'refused': None}
      reason = self.trouble(cs, sm, lamp, now) or ('parking' if any(self.now.values()) else None) or \
        ('too_soon' if now - self.opened < AGAIN else None)
      if reason:
        return self._end(reason, now)
      self.params.put_int_nonblocking(PARAM, 0)
      self.opened, self.way = now, 0
      return self._ask('open', EXTENDED, now)
    self._tell(now)
    if self.phase == 'back':
      return self._back(now)
    stopped = 'stopped' if action == 'stop' else self._moves(cs)
    if stopped:
      self.seen['stopped'] = stopped
      return self._ask('back', ENABLE, now)
    if self.phase == 'quiet':
      if now - self.asked_at < QUIET:
        return []
      quiet = now - max(self.heard[STEER], self.heard[DRIVE]) > SILENT
      self.seen['quiet'] = 'quiet' if quiet else 'goes_on'
      if quiet:
        self.seen['way'] = WAYS[self.way][0]
        return self._ask('back', ENABLE, now)
      return self._next(now)
    wanted = b'\x50\x03' if self.phase == 'open' else bytes((0x68, WAYS[self.way][1][2]))
    if self.reply is not None and self.reply.startswith(wanted):
      if self.phase == 'open':
        return self._ask('ask', WAYS[0][1], now)
      self.phase, self.asked_at = 'quiet', now
      return []
    refused = self.reply is not None and self.reply[0] == 0x7F
    if not refused and now < max(self.asked_at + REPLY, self.wait):
      return []
    self.seen['quiet'] = 'refused' if refused else 'no_answer'
    self.seen['refused'] = self.reply[-1] if refused else None
    return self._ask('back', ENABLE, now) if self.phase == 'open' else self._next(now)

  @staticmethod
  def _moves(cs):
    """What ends it at once. The computer's own silence is no reason here"""
    checks = (cs.canValid, 'can'), (str(cs.gearShifter) == 'park', 'not_park'), (cs.standstill and abs(cs.vEgo) < .05, 'moving')
    return next((reason for good, reason in checks if not good), None)

  def _ask(self, phase, data, now):
    self.phase, self.asked_at, self.reply, self.wait, self.told_default = phase, now, None, 0., False
    return [CanData(APRK, data, 0)]

  def _next(self, now):
    self.way += 1
    if self.way < len(WAYS) and now - self.opened < LATEST:
      return self._ask('ask', WAYS[self.way][1], now)
    return self._ask('back', ENABLE, now)

  def _back(self, now):
    """Asked back, then the ordinary session. Both go out whatever happened before"""
    waited = now - self.asked_at
    if not self.told_default:
      if waited < .1:
        return []
      self.told_default = True
      return [CanData(APRK, DEFAULT, 0)]
    here = now - min(self.heard[STEER], self.heard[DRIVE]) < .1
    if here and waited > .5 or waited > BACK:
      return self._end('stays' if not here else self.seen['stopped'] or self.seen['quiet'], now)
    return []
