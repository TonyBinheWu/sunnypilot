"""The EV6 creeps forward while the driver, who sits in it, holds a button on the phone.

Only within an ordinary cruise: the driver shifts to D, holds the brake and engages it with the car's own button. What the Panda allows, the pedals,
the doors and everything else that ends a cruise stay as they are. This only takes the place of the planner: never faster than walking, and it
brakes and holds as soon as nobody holds the button.

A cruise belongs to the phone when the phone was unlocked before it was engaged at walking speed or less. It stays so until the driver ends it. A
lost connection must never let the car speed up to the set speed, and neither may one that hangs for a moment while the cruise is engaged. So
whether the phone is there is judged much more generously (THERE) than whether its button is held (GAP): in doubt the car only stands still.
A cruise that was engaged without the phone is not touched at all.

The web server tells when it last heard of the phone, by the clock both processes share. So it does not matter how long a message takes or whether
the server hangs: what is older than GAP is a button that was let go.
"""
import math
import time
from pathlib import Path

from opendbc.car.hyundai.values import HyundaiFlags
from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

PARAM = 'PhoneCreep'
ROOT = Path('/dev/shm/carrot-phone-creep')
SPEED = 1.5 / 3.6          # m/s, it overshoots a little and shall stay near 2 km/h
TOO_FAST = 4 / 3.6         # m/s, something is wrong then
FARTHEST = 10.             # m of one press
GAP = .3                   # s without a word of the phone until the button counts as let go
THERE = 60.                # s since the last word of an unlocked phone in which a new cruise belongs to it
DROVE = 10 / 3.6           # m/s, driving faster than this since then ends that
CLOSE = 2.5                # m to a vehicle ahead by radar
READ = .03                 # s between two looks at what the phone says
PICK_UP = .3               # m/s^2 that the speed wanted may grow
KP, KI = 1., .4
AHEAD, MOST_AHEAD = .8, .25         # s that the car is late, its speed is judged for then
PUSH, PUSH_MOST = .9, .6   # m/s^2 at most, and how much may be learned on a slope, up or down
# An EV6 and an EV9 let go of their hold some 0.7 s after they are asked to, whatever they are asked for, and jump to 0.4 m/s then. So nothing is
# built up while they stand. More is only asked for when they stay, as they may uphill.
START, STAYS, MORE, START_MOST = .3, 1.2, .25, .9  # m/s^2, s, m/s^3, m/s^2
ROLLS = .25                # m/s that the speed wanted begins with once it moves
BRAKE = -1.5               # m/s^2
AT_ONCE = -5.              # m/s^3 told with it, the car's own message would otherwise build it up over 1.5 s
STANDS = .1                # m/s


def available(cp):
  return (cp.carFingerprint == 'KIA_EV6' and bool(cp.flags & HyundaiFlags.CANFD) and cp.openpilotLongitudinalControl
          and not cp.passive and not cp.dashcamOnly)


class PhoneLink:
  """For the process that talks to the phone."""
  def __init__(self, root=ROOT):
    self.root = root

  def tell(self, heard, press, hold):
    """heard: time.monotonic() of the last message that really came from the phone. press: another number for every new press."""
    # Keep the last one with hold=False when the connection is lost, and clear() only when the page is locked
    atomic_json(self.root / 'request.json', {'heard': float(heard), 'press': int(press), 'hold': bool(hold)})

  def clear(self):
    (self.root / 'request.json').unlink(missing_ok=True)

  def status(self, now=None):
    """{'session', 'moving', 'moved', 'speed', 'reason'} or None where nobody answers."""
    value = read_json(self.root / 'state.json')
    now = time.monotonic() if now is None else now
    return value if isinstance(value, dict) and type(value.get('stamp')) is float and 0 <= now - value['stamp'] < .5 else None


class PhoneCreep:
  def __init__(self, cp, params, root=ROOT):
    self.enabled, self.root = available(cp) and params.get_bool(PARAM), root
    self.heard, self.press, self.hold = -math.inf, -1, False
    self.broken, self.drove = False, -math.inf
    self.read_at = self.told_at = self.last = 0.
    self.session = self.was_enabled = False
    self.going = None      # the press that moves the car
    self.over = -1         # presses up to this one are used up
    self.reason = None
    self.moved = self.wanted = self.learned = self.stood = 0.

  def _read(self, now, *, force=False):
    if now < self.read_at and not force:
      return
    self.read_at = now + READ
    path = self.root / 'request.json'
    value = read_json(path)
    good = (isinstance(value, dict) and type(value.get('heard')) is float and math.isfinite(value['heard']) and type(value.get('press')) is int
            and type(value.get('hold')) is bool)
    self.heard, self.press, self.hold = (value['heard'], value['press'], value['hold']) if good else (-math.inf, self.press, False)
    self.broken = not good and path.exists()

  def _trouble(self, cs, active, lead):
    checks = (
      (cs.canValid and not cs.canTimeout and math.isfinite(cs.vEgo) and math.isfinite(cs.aEgo), 'can'),
      (not cs.brakePressed, 'brake'),
      (not cs.gasPressed, 'gas'),
      (str(cs.gearShifter) == 'drive', 'gear'),
      (not cs.doorOpen, 'door'),
      (not cs.seatbeltUnlatched, 'belt'),
      (not cs.parkingBrake, 'parking_brake'),
      (not cs.brakeHoldActive, 'auto_hold'),
      (not (cs.stockAeb or cs.stockFcw), 'aeb'),
      (active, 'inactive'),
      (cs.vEgo <= TOO_FAST, 'fast'),
      (not lead.status or lead.dRel > CLOSE, 'close'),
    )
    return next((reason for good, reason in checks if not good), None)

  def _end(self, reason):
    self.over = max(self.over, self.going if self.going is not None else self.press)
    self.going, self.reason = None, reason

  def update(self, cs, enabled, active, lead, now=None):
    """(m/s^2, whether the car shall hold still, m/s^3) or None where the planner goes on as ever. active: openpilot has the pedals."""
    if not self.enabled:
      return None
    now = time.monotonic() if now is None else now
    dt = min(max(now - self.last, 0.), .05)
    self.last = now
    engaged = enabled and not self.was_enabled
    self._read(now, force=engaged)
    if cs.vEgo > DROVE:
      self.drove = now
    here = 0 <= now - self.heard <= GAP
    there = self.broken or 0 <= now - self.heard <= THERE and self.heard > self.drove
    if engaged:
      self.session = there and not cs.vEgo > TOO_FAST  # a speed that is not a number counts as slow
      self.going, self.over, self.reason = None, self.press, None  # a button that is already held does nothing
    elif not enabled:
      self.session, self.going = False, None
    self.was_enabled = enabled

    command = self._drive(cs, active, lead, here, dt) if self.session else None
    if there or self.session:
      self._tell(now, cs, enabled, self._trouble(cs, active, lead) if self.session else None)
    return command

  def _drive(self, cs, active, lead, here, dt):
    trouble = self._trouble(cs, active, lead)
    if self.going is not None:
      self.moved += max(cs.vEgo, 0.) * dt if math.isfinite(cs.vEgo) else 0.
      reason = (trouble or ('lost' if not here else 'released' if not self.hold or self.press != self.going else
                            'limit' if self.moved >= FARTHEST else None))
      if reason:
        self._end(reason)
    elif here and self.hold and self.press > self.over:
      if trouble or not cs.standstill:
        self._end(trouble or 'released')
      else:
        self.going, self.reason, self.moved, self.wanted, self.learned, self.stood = self.press, None, 0., 0., 0., 0.

    if self.going is None:
      self.wanted = self.learned = 0.
      return BRAKE, cs.standstill or cs.vEgo < STANDS, AT_ONCE
    if cs.standstill:
      self.stood += dt
      push = min(START + MORE * max(self.stood - STAYS, 0.), START_MOST)
      self.wanted, self.learned = ROLLS, min(max(self.learned, push - START), PUSH_MOST)  # what a slope needed is kept
      return max(push, self.learned + KP * ROLLS), False, 0.
    self.stood = max(self.stood - dt, 0.)
    self.wanted = min(SPEED, self.wanted + PICK_UP * dt)
    error = self.wanted - cs.vEgo - min(max(AHEAD * cs.aEgo, -MOST_AHEAD), MOST_AHEAD)
    self.learned = min(max(self.learned + KI * error * dt, -PUSH_MOST), PUSH_MOST)
    accel = min(max(KP * error + self.learned, BRAKE), PUSH)
    return accel, False, AT_ONCE if accel < 0 else 0.

  def _tell(self, now, cs, enabled, trouble):
    if now < self.told_at:
      return
    self.told_at = now + .1
    # Neither openpilot nor the car engages a cruise while Auto Hold has the brakes
    reason = self.reason or trouble if self.session else 'engaged_before' if enabled else 'auto_hold' if cs.brakeHoldActive else 'need_engage'
    try:
      atomic_json(self.root / 'state.json', {'stamp': now, 'session': self.session, 'moving': self.going is not None, 'moved': round(self.moved, 1),
                                             'speed': round(cs.vEgo, 2) if math.isfinite(cs.vEgo) else 0., 'reason': reason})
    except OSError:
      pass
