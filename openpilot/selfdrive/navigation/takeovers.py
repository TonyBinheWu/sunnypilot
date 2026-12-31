"""Notes when the driver has to take over from the assistance, and what for if they say so.

Taking over is braking while the car regulates the speed, or turning the wheel against what it steers. Steering assistance that ends on the
road without the driver is noted as well, but not asked about: it may have been the button. Ordinary things do not count: signalling,
standing, parking, switching off, a hand that only rests on the wheel. Nothing here controls the car and nothing is sent.

The cockpit asks once, when the car drives calmly again. The answer is optional, the list can be filled in later while parked.
"""
import json
from math import isfinite
import os
from pathlib import Path
import time

from opendbc.car.moving_contacts import STEER_TO_CURVE

STATE = Path(os.environ.get('CARROT_DATA_DIR', '/data/carrot')) / 'state'
FILE, ANSWERS = STATE / 'takeovers.jsonl', STATE / 'takeover_reasons.json'  # the first only written here, the second only by the web server
ASK = Path('/dev/shm/carrot_takeover.json')
KEEP = 200
REASONS = ('lane', 'brake', 'turn', 'other', 'fine')  # fine: nothing was wrong

FASTER_THAN = 15 / 3.6       # m/s
BRAKED, SLOWER, HARD = .3, 1.5, -1.  # s on the pedal, m/s that the car got slower or m/s² it slowed down with
HELD, AGAINST, TURNED = .5, .5, 5.  # s with a hand that turns the wheel, m/s² or degrees that it differs from before
BEFORE = 1.                  # s that the assistance was on
OVER = 1.5                   # s without the driver until it is over
CALM_AFTER, CALM, ASK_FOR, TOO_LATE = 1.5, 1.2, 8., 40.  # s, m/s² to the side, s that it is asked, s after which it is not asked any more
BETWEEN = 60.                # s between two questions
STALE = 1.                   # s


class Takeovers:
  def __init__(self, keep, ask=lambda row: None, segment=lambda: ('', 0)):
    """keep(row) once an event has ended, ask(id or None), segment(): name of the recording that is written now and s since it began."""
    self.keep, self.ask, self.segment = keep, ask, segment
    self.last = None
    self.on = {'speed': 0., 'steer': 0.}  # s that each has been active
    self.pedal = self.hand = 0.
    self.offset = self.speed_before = None
    self.event = self.waiting = None
    self.asking, self.asked = None, -1e9

  def _finish(self, now):
    event, self.event = self.event, None
    event['seconds'] = round(event.pop('seen') - event['begin'], 1)
    begin = event.pop('begin')
    self.keep(event)
    if event['what'] != 'off':
      self.waiting = event['id'], begin, now

  def update(self, now, wall, car, control, changing=False):
    """control: carControl or None. changing: a lane change is going on."""
    dt = 0. if self.last is None else now - self.last
    if not 0. <= dt < STALE:
      self.on = {'speed': 0., 'steer': 0.}
      self.pedal = self.hand = dt = 0.
      self.offset = None
      if self.event:
        self._finish(now)
    self.last = now
    speed, signalling = float(car.vEgo), car.leftBlinker or car.rightBlinker or changing
    drive = str(car.gearShifter) == 'drive' and speed > FASTER_THAN
    active = {'speed': control is not None and bool(control.longActive), 'steer': control is not None and bool(control.latActive)}
    # How the wheel stands compared with what is asked for. Its zero and the bend of the road are not known here, so only a change counts.
    wanted = float(control.actuators.curvature) if control is not None else 0.
    side = (wanted + float(car.steeringAngleDeg) * STEER_TO_CURVE) * speed ** 2
    pressed = bool(car.steeringPressed)
    if not pressed and isfinite(side):
      self.offset = side if self.offset is None else self.offset + (side - self.offset) * min(1., dt / .5)

    braking = bool(car.brakePressed) and drive and self.on['speed'] >= BEFORE
    if braking and self.pedal == 0.:
      self.speed_before = speed
    self.pedal = self.pedal + dt if braking else 0.
    turned = 0. if self.offset is None else abs(side - self.offset)
    against = (pressed and drive and not signalling and self.on['steer'] >= BEFORE
               and turned > min(AGAINST, TURNED * STEER_TO_CURVE * speed ** 2))
    self.hand = self.hand + dt if against else max(0., self.hand - dt)
    what = 'brake' if self.pedal >= BRAKED and (self.speed_before - speed > SLOWER or car.aEgo < HARD) else 'steer' if self.hand >= HELD else None
    if (what is None and drive and not signalling and control is not None and self.on['steer'] >= BEFORE and not active['steer']
        and not car.brakePressed and not pressed):
      what = 'off'
    # The brake switches the assistance off: it has been on until just now, so its time goes on while the pedal is held
    for key, value in active.items():
      if value:
        self.on[key] += dt
      elif not (key == 'speed' and car.brakePressed):
        self.on[key] = 0.
    if what and self.event is None:
      segment, at = self.segment()
      began = self.speed_before if what == 'brake' else speed
      self.event = {'id': str(int(wall * 1000)), 'time': round(wall, 1), 'what': what, 'speed': round(began * 3.6),
                    'angle': round(float(car.steeringAngleDeg)), 'segment': segment, 'at': at, 'begin': now, 'seen': now}
    if self.event:
      if what or car.brakePressed or pressed:
        self.event['seen'] = now
      elif now - self.event['seen'] >= OVER:
        self._finish(now)
    self._question(now, speed, float(car.steeringAngleDeg), signalling or car.brakePressed or pressed, drive)

  def _question(self, now, speed, angle, busy, drive):
    if self.asking:
      if now - self.asked >= ASK_FOR or not drive:
        self.asking = None
        self.ask(None)
    elif self.waiting:
      number, begin, ended = self.waiting
      if now - begin > TOO_LATE or now < ended or now - self.asked < BETWEEN:
        self.waiting = None
      elif drive and not busy and now - ended >= CALM_AFTER and abs(angle) * STEER_TO_CURVE * speed ** 2 < CALM:
        self.asking, self.asked, self.waiting = number, now, None
        self.ask(number)


def recording(root):
  """(name, s since it began) of the minute that is being written. The logger removes its lock file when it has closed one."""
  try:
    folders = [e for e in os.scandir(root) if '--' in e.name and e.is_dir(follow_symlinks=False)]
    newest = max(folders, key=lambda e: e.stat().st_mtime, default=None)
    if newest and any(n.endswith('.lock') for n in os.listdir(newest.path)):
      return newest.name, round(min(max(time.time() - newest.stat().st_mtime, 0.), 60.))  # noqa: TID251 - file times are wall clock
  except OSError:
    pass
  return '', 0


def _replace(path, text):
  path.parent.mkdir(parents=True, exist_ok=True)
  temporary = path.with_suffix('.tmp')
  temporary.write_text(text)
  os.replace(temporary, path)


def rows(path=FILE):
  result = []
  try:
    for line in Path(path).read_text().splitlines()[-KEEP:]:
      value = json.loads(line)
      if isinstance(value, dict) and isinstance(value.get('id'), str):
        result.append(value)
  except (OSError, ValueError):
    pass
  return result


def append(row, path=FILE):
  try:
    _replace(Path(path), ''.join(json.dumps(r, separators=(',', ':')) + '\n' for r in [*rows(path), row][-KEEP:]))
  except OSError:
    pass


def answers(path=ANSWERS):
  try:
    value = json.loads(Path(path).read_text())
    return {k: v for k, v in value.items() if v in REASONS} if isinstance(value, dict) else {}
  except (OSError, ValueError):
    return {}


def answer(number, reason, path=ANSWERS, events=FILE):
  """Raises ValueError for anything unknown. reason None takes the answer back."""
  if reason is not None and reason not in REASONS:
    raise ValueError('reason')
  known = {row['id'] for row in rows(events)}
  if number not in known:
    raise ValueError('id')
  given = {k: v for k, v in answers(path).items() if k in known}
  given.pop(number, None)
  if reason is not None:
    given[number] = reason
  _replace(Path(path), json.dumps(given, separators=(',', ':')))


def ask(number, path=ASK):
  """Tells the web server that the cockpit may ask now."""
  try:
    if number is None:
      path.unlink(missing_ok=True)
    else:
      _replace(path, json.dumps({'id': number, 'until': time.monotonic() + ASK_FOR}))
  except OSError:
    pass


def asked(now, path=ASK, given=None):
  """[number, s that are left] or None."""
  try:
    value = json.loads(path.read_bytes())
    left = value['until'] - now
    if not 0 < left <= ASK_FOR or value['id'] in (answers() if given is None else given):
      return None
    return [str(value['id']), round(left, 1)]
  except (OSError, ValueError, KeyError, TypeError):
    return None
