"""Keeps a recognized traffic light on the screen while single pictures miss it. Display only, never read by the planner."""

LAMPS = {'red': 1 / 6, 'yellow': .5, 'green': 5 / 6}  # place along the housing
PLANNER = {1: 'red', 2: 'green'}
MOVING = {'red': 5., 'yellow': 2., 'green': 3.}       # s a color stays after it was last seen
STANDING_RED = 10.                                    # s, the light is often above the picture then
HOUSING = 2.                                          # s a light without a known color stays
SWITCH = .5                                           # s until another color replaces red
GAP = 2.                                              # s without any update: another drive
BEHIND = 4.                                           # m ahead, closer lights are passed


def limit(color, moving):
  return STANDING_RED if color == 'red' and not moving else MOVING.get(color, HOUSING)


class LampMemory:
  """One color for one light. Red shows at once, everything else has to last before it replaces red."""
  def __init__(self):
    self.last = None
    self.reset()

  def reset(self):
    self.color = self.at = self.seen_at = self.other = self.since = None

  def update(self, now, *, seen=None, planner=0, moving=True):
    """seen: color of a recognized light, 'unknown' for its housing only. planner: 1 stops, 2 drives."""
    if self.last is not None and not 0 <= now - self.last <= GAP:
      self.reset()
    self.last = now
    if self.color and now - self.at > limit(self.color, moving):
      self.color = None
    if seen is not None:
      self.seen_at = now
    # The planner also reports 2 on every free road. Alone it only ends a red light.
    wanted = 'red' if 'red' in (seen, PLANNER.get(planner)) else seen if seen in LAMPS else \
      'green' if planner == 2 and (seen is not None or self.color == 'red') else None
    if wanted is None or wanted == self.color or wanted == 'red' or self.color != 'red':
      self.other = None
      if wanted:
        self.color, self.at = wanted, now
    else:
      if wanted != self.other:
        self.other, self.since = wanted, now
      if now - self.since >= SWITCH:
        self.color, self.at, self.other = wanted, now, None
    return self.color or ('unknown' if self.seen_at is not None and now - self.seen_at <= HOUSING else None)


def bearing(row):
  return row[1] / max(row[0], 1.) if not isinstance(row[0], str) else row[1] if row[0] == 'bearing' else row[1] - .5


def apart(a, b):
  """How far two observations are from being the same light, None if they are not."""
  if a[3] != b[3]:
    return None
  if not isinstance(a[0], str) and not isinstance(b[0], str):
    dz, dx = abs(a[0] - b[0]), abs(a[1] - b[1])
    return dz / 10 + dx if dz < 3 + .2 * a[0] and dx < 3 else None
  difference = abs(bearing(a) - bearing(b))
  return 10 * difference if difference < .15 else None


def replaced(row, **values):
  return row._replace(**values) if hasattr(row, '_replace') else (*row[:4], values['color'], values['fraction'])


def main_color(rows):
  colors = {row[4] for row in rows}
  return next((color for color in (*LAMPS, 'unknown') if color in colors), None)


class SignalHold:
  """The lights of the 3D scene, and one lamp for the instruments."""
  def __init__(self):
    self.lamp = LampMemory()
    self.reset()

  def reset(self):
    self.lamp.reset()
    self.heads, self.horizontal, self.last = [], False, None  # heads: [row, seen, color seen]

  def update(self, now, rows, hint=None, planner=0, speed=0., turn=0.):
    """rows as from visible_signals, hint as from signal_hint. Returns both without gaps and the color of the lamp."""
    if self.last is not None and not 0 <= now - self.last <= GAP:
      self.reset()
    dt, self.last = 0. if self.last is None else now - self.last, now
    moving = speed > .3
    before, passed = [], False
    for row, seen, colored in self.heads:
      if not isinstance(row[0], str):
        z, x = row[0] - speed * dt, row[1] + turn * dt * row[0]
        if z < BEHIND:
          passed = True
          continue
        row = (z, x, *row[2:])
      before.append([row, seen, colored])
    shown = []
    for row in rows:
      matches = [(d, i) for i, old in enumerate(before) if (d := apart(row, old[0])) is not None]
      old = before.pop(min(matches)[1]) if matches else None
      colored = now
      if row[4] == 'unknown' and old and old[0][4] != 'unknown' and now - old[2] <= limit(old[0][4], moving):
        row, colored = replaced(row, color=old[0][4], fraction=old[0][5]), old[2]
      shown.append([row, now, colored])
    # A light that was not matched may be one of the new ones: never show more than there were.
    spare = max(0, len(self.heads) - passed - len(shown))
    missed = [old for old in before if now - old[1] <= limit(old[0][4], moving)]
    self.heads = shown + sorted(missed, key=lambda old: -old[1])[:spare]
    if hint:
      self.horizontal = hint[0]
    elif rows:
      self.horizontal = rows[0][3]
    if passed and not self.heads and not hint:
      self.lamp.reset()
    color = self.lamp.update(now, seen=main_color(rows) or ('unknown' if hint else None), planner=planner, moving=moving)
    # Half a metre is fine enough for a light nobody sees right now, the scene is not drawn anew for less.
    heads = tuple(row if seen == now or isinstance(row[0], str) else (round(row[0] * 2) / 2, round(row[1] * 4) / 4, *row[2:])
                  for row, seen, _ in self.heads)
    return heads, (self.horizontal, color, LAMPS.get(color, .5)) if color and not heads else None, color
