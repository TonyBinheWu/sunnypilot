"""A vehicle very close to ours presses it a little: ours gives way and gets slimmer, and the drawn bodies always keep some room. Display only.

The cockpit app does the same in carrot/web/src/features/cockpit/squeeze.js.
"""
from math import exp

FEEL, FULL = 1.05, .25   # m of room at which it starts and is complete
KEEP = .28               # m that drawn bodies are apart at least
PUSH, NUDGE = .30, .22   # m that our car gives way to the side and along
SLIM, SHORT = .08, .05   # part that it gets slimmer and shorter
REACH = 1.2              # m before and behind our car where another counts as beside it
SOFT = .16               # s


def pressed(gap):
  t = min(1., max(0., (FEEL - gap) / (FEEL - FULL)))
  return t * t * (3 - 2 * t)


class Squeeze:
  def __init__(self):
    self.reset()

  def reset(self):
    self.side = self.along = self.slim = self.short = 0.

  def update(self, bodies, own, dt):
    """bodies: (forward, right, half length, half width). own: (rear end, front end, half width). Returns where to draw them to the right."""
    rear, front, half = own
    left = right = ahead = behind = 0.
    beside = []
    for z, x, long, wide in bodies:
      apart = max(z - long - front, rear - z - long)       # along the road, negative beside us
      room = abs(x) - half - wide
      part = min(1., max(0., 1 - apart / REACH)) if room > -.4 or apart < 0 and abs(x) > .8 else 0.
      beside.append(part)
      if part > 0:
        force = part * pressed(room)
        left, right = (max(left, force), right) if x < 0 else (left, max(right, force))
      elif abs(x) < half + wide - .3 and apart > -1.:
        if z > front:
          ahead = max(ahead, pressed(apart))
        else:
          behind = max(behind, pressed(apart))
    k = 1 - exp(-dt / SOFT)
    self.side += (PUSH * (left - right) - self.side) * k
    self.along += (NUDGE * (behind - ahead) - self.along) * k
    self.slim += (SLIM * max(left, right) - self.slim) * k
    self.short += (SHORT * max(ahead, behind) - self.short) * k
    result = []
    for (_, x, _, wide), part in zip(bodies, beside, strict=True):
      away = half * (1 - self.slim) + wide + KEEP
      if part > 0:
        side = 1 if x > 0 else -1
        short = side * self.side + away - side * x         # how much is missing
        x += side * max(0., short) * min(1., part * 2)
      result.append(x)
    return result
