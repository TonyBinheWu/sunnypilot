"""Day, night and tunnels for the device's 3D scene, from the light the camera sees and the installed map. Display only."""
import json
from math import inf
import os
from pathlib import Path

DARK, BRIGHT = 8., 3.     # % of the longest exposure. Between them the colours stay as they are.
HOLD = 2.5                # s before a change of light counts, a bridge or a tree is shorter
BLEND = .8                # s from one set of colours to the other
APPROACH = 110.           # m ahead an entrance is shown
NEAR = 30.                # m, the position on the map is that good at best
CONFIRM = .4              # s of sudden darkness at an entrance
MISSED = 25.              # m past an entrance without darkness: the car took another road
LOST = 3.                 # s an entrance ahead is kept without a position, reception ends in front of it
AWAY = 4.                 # s on the map away from any tunnel
LONGEST = 1200.           # s
SHARED = Path('/dev/shm/carrot-scene-light.json')  # what the device's own screen shows, for the cockpit app
SHARED_AGE = 3.           # s
SEEN = 400.               # m, further away nothing of a tunnel is drawn


def ease(value, target, dt, seconds):
  if inf in (value, target) or -inf in (value, target):
    return target
  return value + (target - value) * min(1., dt / seconds)


def shared_span(tunnel):
  """Start and end in m ahead without the endless ones, JSON has none."""
  return None if tunnel is None else [round(max(-SEEN, min(SEEN, v)), 1) for v in tunnel]


def read_light(now, path=SHARED):
  """{'night', 'tunnel', 'span'} as on the device's screen, None while that does not show the 3D view."""
  try:
    value = json.loads(path.read_bytes())
    if 0 <= now - value['time'] < SHARED_AGE:
      # 'ambient' is the light outside, also while the driver has chosen the colours of the device
      span = value.get('span')
      if span is not None:  # it came nearer since then
        moved = float(value.get('speed', 0.)) * (now - value['time'])
        span = [float(v) - moved for v in span]
      return {**{key: value[key] is True for key in ('night', 'tunnel')}, 'ambient': value.get('ambient', value['night']) is True,
              'outside': value.get('outside', value['night']) is True, 'span': span}
  except (OSError, ValueError, KeyError, TypeError):
    pass
  return None


class SceneLight:
  AUTO, ALWAYS_DAY, ALWAYS_NIGHT = 0, 1, 2  # parameter DeviceSceneLight

  def __init__(self):
    self.choice = self.AUTO
    self.shared, self.shared_at = None, -inf
    self.session = None
    self.value = 1.       # 0 day, 1 night
    self.travel = 0.      # m, moves the lamps
    self.speed = 0.
    self._reset()

  def _reset(self):
    self.last = self.dark = self.since = self.usual = None
    self.inside = self.leaving = False
    self._forget()

  def _forget(self):
    self.start = self.end = None  # m ahead of the car
    self.sure = self.missed = False
    self.gloom = self.light = self.away = self.seen = self.entered = None

  def share(self, now, path=SHARED):
    state = {'night': self.night, 'tunnel': self.inside, 'ambient': self.ambient}
    span = shared_span(self.tunnel)
    if state == self.shared and 0 <= now - self.shared_at < (1 if span is None else .2):
      return
    self.shared, self.shared_at = state, now
    try:
      temporary = path.with_suffix('.tmp')
      temporary.write_text(json.dumps({**state, 'outside': self.outside, 'span': span, 'speed': self.speed, 'time': now}))
      os.replace(temporary, path)
    except OSError:
      pass  # display only

  @property
  def ambient(self):
    return self.dark is not False or (self.inside and not self.leaving)

  @property
  def outside(self):
    """Whether it is dark in front of the tunnel, also while the camera sees nothing but the tunnel."""
    return self.usual is None or self.usual > DARK if self.inside else self.dark is not False

  @property
  def night(self):
    """Text changes at once in the middle of the blend, it is never grey on grey."""
    return self.value >= .5

  @property
  def tunnel(self):
    """Start and end of the tunnel to draw, in m ahead of the car."""
    if self.start is None:
      return None
    if self.inside:
      return self.start, self.end
    if self.sure and not self.missed and self.start < APPROACH:
      return max(self.start, 6.), max(self.end, 40.)  # not into it before it gets dark
    return None

  def update(self, session, now, light, speed, hit=None, located=False, choice=AUTO):
    """light: 100 - exposure in percent, negative when unknown. hit: (start, end, sure) from the map."""
    if session != self.session or self.last is None or now < self.last:
      self.session = session
      self._reset()
      self.last = now
      self.value = {self.ALWAYS_DAY: 0., self.ALWAYS_NIGHT: 1.}.get(choice, self.value)
    self.choice = choice
    dt, self.last = min(now - self.last, .2), now
    exposure = 100. - light if light >= 0 else None
    self.speed = max(0., speed)
    self.travel = (self.travel + self.speed * dt) % 1200
    if exposure is not None:
      if self.dark is None:
        self.dark = exposure > (DARK + BRIGHT) / 2
        self.value = float(self.dark) if choice == self.AUTO else self.value
      want = exposure > DARK if self.dark is False else exposure >= BRIGHT
      self.since = None if want == self.dark else self.since if self.since is not None else now
      if self.since is not None and now - self.since >= HOLD:
        self.dark, self.since = want, None
    self._tunnel(now, dt, exposure, max(0., speed) * dt, hit, located)
    target = {self.ALWAYS_DAY: 0., self.ALWAYS_NIGHT: 1.}.get(choice, float(self.ambient))
    self.value += max(-dt / BLEND, min(dt / BLEND, target - self.value))

  @staticmethod
  def _lasting(since, now, active):
    return None if not active else now if since is None else since

  def _tunnel(self, now, dt, exposure, moved, hit, located):
    if self.start is not None:
      self.start -= moved
      self.end -= moved
    if self.inside:
      self._inside(now, dt, exposure, moved, hit, located)
      return
    if exposure is not None and (hit is None or hit[0] > 2 * NEAR):
      self.usual = exposure if self.usual is None else ease(self.usual, exposure, dt, 10.)
    if hit is not None:
      self.seen, self.sure = now, bool(hit[2])
      if self.start is None or hit[0] - self.start > 40:
        self.start, self.end = hit[:2]
        self.missed = False
      else:
        self.start, self.end = ease(self.start, hit[0], dt, .5), ease(self.end, hit[1], dt, .5)
    elif self.seen is not None and (now - self.seen > LOST or located and now - self.seen > .6):
      self._forget()
    if self.start is None:
      return
    usual = self.usual if self.usual is not None else BRIGHT
    self.gloom = self._lasting(self.gloom, now, self.dark is False and exposure is not None and
                               (exposure > DARK or exposure > max(1.5, 4 * usual)))
    dark_now = self.gloom is not None and now - self.gloom >= CONFIRM
    at_night = self.dark is True and self.sure and self.start <= 0
    if self.start < NEAR and not self.missed and (dark_now or at_night):
      self.inside, self.leaving, self.entered, self.away, self.light = True, False, now, None, None
    elif self.start < -MISSED:
      self.missed = True

  def _inside(self, now, dt, exposure, moved, hit, located):
    if self.start > -30:
      self.start -= max(0., 40 * dt - moved)  # the entrance passes even if the map had it further ahead
    if self.leaving:
      self.end = min(self.end, 45.) - max(0., 25 * dt - moved)
      if self.end < -12:
        self.inside = self.leaving = False
        self._forget()
      return
    if hit is not None and hit[0] <= 0:
      self.end = ease(self.end, hit[1], dt, 1.)
    self.light = self._lasting(self.light, now, exposure is not None and exposure < max(BRIGHT / 2, min(BRIGHT, 2 * (self.usual or 0.))))
    self.away = self._lasting(self.away, now, located and hit is None)
    night = self.outside  # entered in the dark: light does not tell where it ends
    bright = self.light is not None and now - self.light >= .3
    if bright:
      self.dark = False  # daylight at the end counts at once
    if (bright or self.away is not None and now - self.away >= AWAY or now - self.entered > LONGEST or
        night and self.end <= 10):
      self.leaving = True
    elif not night:
      self.end = max(self.end, 35.)  # the map may end the tunnel too early
