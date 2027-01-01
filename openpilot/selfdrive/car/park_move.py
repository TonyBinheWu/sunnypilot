"""The EV6 goes forward or back at walking pace while a button on the phone is held, by the messages of its parking computer.

It begins and ends in P. The car shifts, builds up and keeps the speed by itself, as in its own parking. This names the direction and whether to go,
and the Panda makes the messages: see opendbc/safety/safety/safety_hyundai_park_move.h. When nothing comes from here any more the Panda stops the
car and shifts to P without us.

Each time the car has to agree first: six messages of other computers answer, see park_hold.py. Without all of them no gear is asked for.
"""
import math
from pathlib import Path

from opendbc.car import CanData
from opendbc.car.hyundai.spas import SPAS, checksum
from openpilot.selfdrive.car.park_hold import ACTIVE, ASK, ASKS, DRIVE, STANDBY, STEER, ParkHold
from openpilot.selfdrive.car.park_probe import AHEAD, PARAM as FOUND
from openpilot.selfdrive.car.park_steer import FRESH, HANDS
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json
from openpilot.selfdrive.controls.lib.phone_creep import FARTHEST, GAP, PhoneLink

PARAM = 'PhoneParkMove'  # asked for on its own: who agreed to creeping forward has not agreed to shifting and going back
ROOT = Path('/dev/shm/carrot-park-move')
GEAR = {'forward': 4, 'back': 2}            # as 0x16A names them
SHIFTED = {'forward': 'drive', 'back': 'reverse'}
AGREE = .8        # s for all six answers
SHIFT = 5.        # s for the gear
PAUSE = 3.3       # s since the last of our messages on the bus, the Panda does not begin anew before
TO_P = 3.         # s after standing until the driver is told to shift to P
MOVES = 8.        # s until it moves once the gear is in. The car's own parking takes 2 to 3
REST = 10.        # s in the gear after a button was let go, for the next one. Then P
GONE = 3.         # s without a word of the phone until it goes to P
SILENT = .2       # s without the answer of the brakes
HANDS_TIME, GRIP = .3, 600
TOO_FAST = 2.4 / 3.6


def frame(state, way, go, ahead=1):
  data = bytearray(SPAS[DRIVE])
  data[15], data[16], data[17], data[19] = state, GEAR[way], ahead, int(go)
  data[:2] = checksum(DRIVE, data).to_bytes(2, 'little')
  return CanData(DRIVE, bytes(data), 0)


class ParkLink(PhoneLink):
  """For the process that talks to the phone."""
  def __init__(self, root=ROOT):
    super().__init__(root)

  def tell(self, heard, press, hold, way='forward'):
    atomic_json(self.root / 'request.json', {'heard': float(heard), 'press': int(press), 'hold': bool(hold), 'way': way})


class ParkMove(ParkHold):
  def __init__(self, cp, params, root=ROOT):
    super().__init__(cp, root)
    self.ahead = 0  # from the test in P. Without a distance that the car listens to without a break nothing is moved
    self.params, self.allowed, self.asked_at = params, False, -math.inf  # the switch works at once where the Panda already allows it
    self.heard_phone, self.press, self.hold, self.way = -math.inf, -1, False, 'forward'
    self.over = None      # presses up to this one are used up. None: the first thing heard is never a press
    self.going = None     # the press that moves the car
    self.to = 'forward'   # where that one goes
    self.reason = None
    self.moved, self.agreed_at, self.geared_at, self.hands_at, self.last = 0., 0., None, None, 0.
    self.lamps = False
    self.out_at, self.stood_at = -math.inf, None

  def observe(self, can_list, now):
    super().observe(can_list, now)
    if self.enabled:
      for _, frames in can_list:
        for address, data, bus in frames:
          if bus == 0 and address == DRIVE and len(data) == SPAS[DRIVE]:
            self.lamps = data[16] != 0 or data[18] & 7 != 0
          elif bus == 128 and address == DRIVE and len(data) == SPAS[DRIVE] and data[15] & 7 in (ASK, ACTIVE):
            self.out_at = now

  def _read(self, now):
    if now < self.read_at:
      return
    self.read_at = now + .02
    value = read_json(self.root / 'request.json')
    good = (isinstance(value, dict) and type(value.get('heard')) is float and math.isfinite(value['heard']) and type(value.get('press')) is int
            and type(value.get('hold')) is bool and value.get('way') in GEAR)
    self.heard_phone = value['heard'] if good else -math.inf
    self.hold = good and value['hold']
    if good:
      self.press, self.way = value['press'], value['way']
      if self.over is None:
        self.over = self.press

  def trouble(self, cs, sm, lamp, now):
    """What ends it. Before it begins, more than that has to be so, see _not_yet."""
    hands = abs(self.torque) >= HANDS
    self.hands_at = (self.hands_at or now) if hands else None
    live = all(sm.valid.get(k) is True and sm.alive.get(k) is True for k in ('carControl', 'selfdriveState'))
    checks = (
      (cs.canValid and not getattr(cs, 'canTimeout', False) and math.isfinite(cs.vEgo), 'can'),
      (now - min(self.heard.values()) < 5 * FRESH and now - min(self.heard[STEER], self.heard[DRIVE]) < FRESH, 'silent'),
      (live and not (sm['carControl'].enabled or sm['selfdriveState'].enabled or cs.cruiseState.enabled), 'openpilot'),
      (not cs.gasPressed, 'gas'),
      (not cs.seatbeltUnlatched, 'belt'),
      (not cs.doorOpen, 'door'),
      (self.stock[STEER] == STANDBY and self.stock[DRIVE] == STANDBY, 'parking'),
      (not self.fault, 'fault'),
      (abs(self.torque) < GRIP and (self.hands_at is None or now - self.hands_at < HANDS_TIME), 'hands'),
      (abs(cs.vEgo) <= TOO_FAST, 'fast'),
    )
    return next((reason for good, reason in checks if not good), None)

  def _not_yet(self, cs, lamp):
    checks = (
      (self.ahead > 0, 'untested'),
      (str(cs.gearShifter) == 'park', 'not_park'),
      (cs.standstill and abs(cs.vEgo) < .05, 'moving'),
      (not cs.brakePressed, 'brake'),
      (not lamp and not self.lamps, 'lamp'),
      (abs(self.torque) < HANDS, 'hands'),
      (not any(self.now.values()) and not 0 <= self.last - self.out_at < PAUSE, 'busy'),
    )
    return next((reason for good, reason in checks if not good), None)

  def _stop(self, reason, now, *, end):
    self.over, self.going, self.reason = max(self.over, self.press), None, reason
    self.phase, self.ended = 'end' if end else 'rest', now
    from openpilot.common.swaglog import cloudlog
    cloudlog.event('park_move', reason=reason, way=self.to, moved=round(self.moved, 2), seconds=round(now - self.begun, 1),
                   answers=[name for name, answered in self.now.items() if answered])

  def _update(self, cs, sm, lamp, now):
    if not self.enabled:
      return []
    dt, self.last = min(max(now - self.last, 0.), .05), now
    self._read(now)
    here = 0 <= now - self.heard_phone <= GAP
    if self.phase is None and here and now - self.asked_at > .5:
      self.asked_at, self.allowed = now, self.params.get_bool(PARAM)
      ahead = self.params.get_int(FOUND)
      self.ahead = ahead if ahead in AHEAD else 0
    if self.phase is None and not (here and self.allowed):
      self.over = max(self.over or 0, self.press)  # a button held before it was allowed does nothing
      return []
    trouble, gear = self.trouble(cs, sm, lamp, now), str(cs.gearShifter)
    if self.phase is None:
      trouble = trouble or self._not_yet(cs, lamp)
      if here and self.hold and self.press > self.over:
        if trouble:
          self.over, self.reason = self.press, trouble
        else:
          self.phase, self.begun, self.agreed_at, self.ended = 'begin', now, now, now
          self._go(now)
    elif self.phase == 'end':
      # The Panda stops it and shifts to P. Nothing is sent from here
      self.stood_at = (self.stood_at or now) if cs.standstill and gear != 'park' else None
      if now - self.ended > .5 and not any(self.now.values()) and (gear == 'park' or now - self.ended > 25):
        self.phase = None
    else:
      self._drive(cs, trouble, gear, here, now, dt)
    if here or self.phase is not None:
      self._tell(now, cs=cs, trouble=trouble)
    if self.phase in (None, 'end'):
      return []
    if self.phase == 'begin':
      return [frame(ASK if now - self.begun < ASKS else ACTIVE, self.to, False, self.ahead)]
    return [frame(ACTIVE, self.to, self.phase == 'go', self.ahead)]

  def _go(self, now):
    self.going, self.to, self.reason, self.moved, self.geared_at, self.went_at = self.press, self.way, None, 0., None, now

  def _drive(self, cs, trouble, gear, here, now, dt):
    if self.now.get('brake') and self.now.get('f5'):  # the brakes and the drive
      self.agreed_at = now
    if trouble:
      return self._stop(trouble, now, end=True)
    if self.phase == 'begin':
      if not (here and self.hold and self.press == self.going):
        return self._stop('released' if here else 'lost', now, end=True)
      if cs.brakePressed:
        return self._stop('brake', now, end=True)
      if len(self.now) >= 6 and all(self.now.values()):
        self.phase, self.went_at = 'go', now
      elif now - self.begun >= AGREE:
        self.seen = {'missing': [name for name in self.now if not self.now[name]]}
        return self._stop('no_answer', now, end=True)
      return None
    if now - self.agreed_at > SILENT:
      return self._stop('let_go', now, end=True)
    if self.phase == 'rest':
      if not 0 <= now - self.heard_phone < GONE:
        return self._stop('lost', now, end=True)
      if here and self.hold and self.press > self.over:
        if cs.brakePressed:
          self.over, self.reason = self.press, 'brake'
        else:
          self.phase = 'go'
          self._go(now)
      elif now - self.ended >= REST:
        return self._stop(self.reason, now, end=True)
      return None
    self.moved += abs(cs.vEgo) * dt
    if not here:
      return self._stop('lost', now, end=False)
    if not self.hold or self.press != self.going:
      return self._stop('released', now, end=False)
    if cs.brakePressed:
      return self._stop('brake', now, end=False)
    if self.moved >= FARTHEST:
      return self._stop('limit', now, end=False)
    if gear == SHIFTED[self.to]:
      self.geared_at = self.geared_at or now
      if self.moved < .05 and now - self.geared_at > MOVES:
        return self._stop('no_move', now, end=True)
    elif self.geared_at is not None or now - self.went_at > SHIFT:
      return self._stop('no_gear', now, end=True)
    return None

  def _tell(self, now, *, force=False, cs=None, trouble=None):
    if cs is None or now < self.told_at and not force:
      return
    self.told_at = now + .05
    session = self.phase is not None
    try:
      atomic_json(self.root / 'state.json', {
        'stamp': now, 'park': True, 'session': session, 'ready': self.phase in ('begin', 'go', 'rest') or not session and trouble is None,
        'moving': self.phase in ('begin', 'go'), 'moved': round(self.moved, 1), 'speed': round(abs(cs.vEgo), 2) if math.isfinite(cs.vEgo) else 0.,
        'shift': self.phase == 'end' and self.stood_at is not None and now - self.stood_at > TO_P,
        'phase': self.phase, 'gear': str(cs.gearShifter), 'reason': self.reason if session else trouble or self.reason,
        'missing': self.seen.get('missing', [])})
    except OSError:
      pass
