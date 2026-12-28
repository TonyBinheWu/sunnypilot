"""The ground beside the road, the planned path as a beam and the glow of our brake lamps in the 3D view. Display only."""
from dataclasses import dataclass
from math import cos, hypot, pi, sin

import numpy as np
import pyray as rl

SKY = ((0xE4E8EB, 0x07080A), (0xCDD2D6, 0x191B1F))  # (day, night) at the top and at the bottom
ROAD = (0xF1F3F5, 0x101114)
GROUND = (0xB9BFC4, 0x9A9EA3)
CURB = (0x9AA1A7, 0xDADDE0)
LINE = 0x868D94  # white paint by day
BEAM_ON, BEAM_OFF = 0x4C97FF, 0xF2F5F8   # we steer, we do not
WIDTH = 5.5        # m of ground shown beside the road
STEP = .15         # m, the height of the curb
FAR = 62.          # m, where the ground has faded out
SURE, UNSURE = .35, 1.1  # m of deviation: drawn completely, not at all
ROWS = 16


class Glow:
  """Quads with a color and opacity at each row. rows: (rgb, opacity left, right, point left, right)."""

  def __init__(self, *strips):
    self.strips = tuple(map(self.facing, strips))

  @staticmethod
  def facing(rows):
    """The renderer leaves out quads that run clockwise: exchange left and right where they do."""
    area = sum((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0]) for (_, _, _, p, q), (_, _, _, r, _) in zip(rows, rows[1:], strict=False))
    return rows if area < 0 else [(c, b, a, q, p) for c, a, b, p, q in rows]

  def draw(self, _font=None):
    rl.rl_set_texture(rl.rl_get_texture_id_default())
    rl.rl_begin(rl.RL_QUADS)
    for rows in self.strips:
      for (c, a, b, p, q), (d, e, f, r, s) in zip(rows, rows[1:], strict=False):
        rl.rl_color4ub(c >> 16 & 255, c >> 8 & 255, c & 255, int(a))
        rl.rl_vertex2f(*p)
        rl.rl_color4ub(d >> 16 & 255, d >> 8 & 255, d & 255, int(e))
        rl.rl_vertex2f(*r)
        rl.rl_color4ub(d >> 16 & 255, d >> 8 & 255, d & 255, int(f))
        rl.rl_vertex2f(*s)
        rl.rl_color4ub(c >> 16 & 255, c >> 8 & 255, c & 255, int(b))
        rl.rl_vertex2f(*q)
    rl.rl_end()
    rl.rl_set_texture(0)


def _line(xs, ys, near, far, camera_z, rows=ROWS):
  """Distances spread evenly on the screen and the position there. Behind the first value it continues straight."""
  xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
  n = min(len(xs), len(ys))
  xs, ys = xs[:n], ys[:n]
  if n < 2 or not (np.isfinite(xs).all() and np.isfinite(ys).all() and (np.diff(xs) > 0).all()):
    return None
  far = min(far, xs[-1])
  if far - near < 4.:
    return None
  z = camera_z + np.geomspace(near - camera_z, far - camera_z, rows)
  return z, np.interp(z, xs, ys)


def confidence(std):
  return min(1., max(0., (UNSURE - std) / (UNSURE - SURE))) if 0 <= std else 0.


class Sides:
  """Opacity of the two sides, eased so that a doubtful edge neither flashes nor vanishes at once."""

  def __init__(self):
    self.value = [0., 0.]

  def update(self, model):
    edges, stds = getattr(model, 'roadEdges', ()), getattr(model, 'roadEdgeStds', ())
    for i in range(2):
      target = confidence(stds[i]) if len(edges) == len(stds) == 2 else 0.
      self.value[i] += (target - self.value[i]) * (.25 if target > self.value[i] else .12)
    return self.value


def ground(edge, side, solid, near_z, camera_z, to_screen, color, curb):
  """edge: x forward and y right. side: -1 left, 1 right. to_screen(right, forward, height)."""
  if solid < .04:
    return None
  line = _line(edge.x, edge.y, near_z, FAR, camera_z)
  if line is None or abs(line[1]).max() > 30:
    return None
  z, x = line
  fade = 255 * solid * np.clip((FAR - z) / (FAR * .62), 0., 1.)
  top, face = [], []
  for d, y, a in zip(z, x, fade, strict=True):
    foot, rim, out = to_screen(y, d, 0.), to_screen(y, d, STEP), to_screen(y + side * WIDTH, d, STEP)
    top.append((color, .8 * a, 0, rim, out))
    face.append((curb, .92 * a, .92 * a, foot, rim))
  return Glow(top, face)


def beam(xs, ys, half, near_z, camera_z, to_screen, color, solid):
  """The path: brightest near the car and gone at its end."""
  line = _line(xs, ys, max(near_z, float(xs[0]) if len(xs) else 0.), 110., camera_z, 22)
  if line is None or abs(line[1]).max() > 30:
    return None
  z, x = line
  fade = 255 * solid * (1 - np.linspace(0, 1, len(z)) ** 2.2)
  core, left, right = [], [], []
  for d, y, a in zip(z, x, fade, strict=True):
    p, q = to_screen(y - half, d, 0.), to_screen(y + half, d, 0.)
    core.append((color, a, a, p, q))
    left.append((color, 0, .55 * a, to_screen(y - half * 1.45, d, 0.), p))
    right.append((color, .55 * a, 0, q, to_screen(y + half * 1.45, d, 0.)))
  return Glow(left, core, right)


def brake_glow(z, half, to_screen):
  """Red light on the road behind the car."""
  strips = []
  for side in (-1, 1):
    rows = []
    for d, a in ((z + 1.3, 0), (z + .5, 175), (z - .3, 135), (z - 1.2, 45), (z - 2.2, 0)):
      middle, out = to_screen(0., d, 0.), to_screen(side * half * 1.5, d, 0.)
      rows.append((0xFF2A20, a, 0, middle, out) if side > 0 else (0xFF2A20, 0, a, out, middle))
    strips.append(rows)
  return Glow(*strips)


@dataclass
class Sign:
  d: float
  y: float
  seen: float
  hits: int = 1


class StopSigns:
  """Signs stand still: they move past with our own motion, and count from the second picture on."""
  KEPT = 4.  # s without seeing it again

  def __init__(self):
    self.signs, self.exposure, self.last = [], None, None

  def update(self, exposure, rows, speed, turn, now):
    """turn: rad/s to the left. Returns (forward, right) of the camera."""
    dt = 0. if self.last is None else now - self.last
    self.last = now
    if not 0 <= dt < 1.5:
      self.signs, dt = [], 0.
    c, s = cos(turn * dt), sin(turn * dt)
    for sign in self.signs:
      d = sign.d - speed * dt
      sign.d, sign.y = d * c - sign.y * s, sign.y * c + d * s
    if exposure is not None and (self.exposure is None or exposure > self.exposure):
      self.exposure = exposure
      for d, y in rows:
        d -= speed * max(0., min(1., now - exposure))
        match = min((sign for sign in self.signs if abs(sign.d - d) < 3 + .3 * d and abs(sign.y - y) < 2 + .06 * d),
                    key=lambda sign: hypot(sign.d - d, sign.y - y), default=None)
        if match is None:
          self.signs.append(Sign(d, y, now))
        else:
          # Its size tells the distance better the nearer it is
          match.d += .5 * (d - match.d)
          match.y += .5 * (y - match.y)
          match.seen, match.hits = now, match.hits + 1
    self.signs = [sign for sign in self.signs if now - sign.seen < self.KEPT and sign.d > 0.][:4]
    return tuple((sign.d, sign.y) for sign in self.signs if sign.hits > 1)


class SignFace:
  """The writing on a sign, drawn over its face."""

  def __init__(self, center, height, text='STOP'):
    self.center, self.height, self.text = center, height, text

  def draw(self, font):
    size = self.height
    if size < 5:
      return
    measured = rl.measure_text_ex(font, self.text, size, 0)
    rl.draw_text_ex(font, self.text, rl.Vector2(self.center[0] - measured.x / 2, self.center[1] - measured.y / 2), size, 0, rl.WHITE)


def stop_sign(face, project, z, x, night):
  """An octagon on a post, larger than life so that it can be recognized from behind and above."""
  height, radius = 2.35, .52
  post = 0xE8EBEE if night > .5 else 0x7A838A
  face('vehicle', [(x - .035, z, 0.), (x + .035, z, 0.), (x + .035, z, height - radius), (x - .035, z, height - radius)], _color(post))
  for r, color, near in ((radius, 0xF7F7F7, 0.), (radius * .9, 0xC81E26, .01)):
    face('vehicle', [(x + r * cos(pi / 8 + k * pi / 4), z - near, height + r * sin(pi / 8 + k * pi / 4)) for k in range(8)], _color(color))
  top, low = project('vehicle', x, z, height + radius), project('vehicle', x, z, height - radius)
  return SignFace(((top[0] + low[0]) / 2, (top[1] + low[1]) / 2), abs(low[1] - top[1]) * .29)


def _color(rgb):
  return rl.Color(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255, 255)
