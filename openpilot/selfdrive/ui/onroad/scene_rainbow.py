"""The planned path of the 3D view in flowing rainbow colors. Display only, the path itself is unchanged."""
import colorsys
from math import isfinite

import numpy as np
import pyray as rl

SLICES = 30
CYCLE = 34.          # m along the path from red to red
FLOW = 11.           # m/s that the colors run ahead
GLOW = 1.35          # width of the soft edge
HUES = tuple(tuple(int(v * 255) for v in colorsys.hls_to_rgb(i / 180, .58, .95)) for i in range(180))


class RainbowRoad:
  """Rows across the path, each with its own color and blended between them. The colors move without building the rows again."""

  def __init__(self, rows):
    self.rows = rows  # (distance, how solid 0 to 1, left and right of the soft edge, left and right of the middle)

  def draw(self, now):
    phase = now * FLOW if isfinite(now) else 0.
    colors = [HUES[round((phase - z) / CYCLE * len(HUES)) % len(HUES)] for z, *_ in self.rows]
    rl.rl_set_texture(rl.rl_get_texture_id_default())  # quads of a plain color, in the same batch as everything else
    rl.rl_begin(rl.RL_QUADS)
    for side, alpha in ((2, 70), (4, 255)):
      for (r, g, b), (u, v, w), near, far in zip(colors, colors[1:], self.rows, self.rows[1:], strict=False):
        rl.rl_color4ub(r, g, b, int(alpha * near[1]))
        rl.rl_vertex2f(*near[side])
        rl.rl_vertex2f(*near[side + 1])
        rl.rl_color4ub(u, v, w, int(alpha * far[1]))
        rl.rl_vertex2f(*far[side + 1])
        rl.rl_vertex2f(*far[side])
    rl.rl_end()
    rl.rl_set_texture(0)


def rainbow_road(xs, ys, half, camera_z, to_screen, *, slices=SLICES):
  """xs, ys: the path forward and to the right. half: of its width in m. to_screen(right, forward) gives a point."""
  xs, ys = np.asarray(xs, dtype=float), np.asarray(ys, dtype=float)
  n = min(len(xs), len(ys))
  xs, ys = xs[:n], ys[:n]
  if n < 2 or not (np.isfinite(xs).all() and np.isfinite(ys).all() and (np.diff(xs) > 0).all()):
    return None
  near, far = max(0., xs[0]), min(110., xs[-1])
  if far - near < 2.:
    return None
  # Even pieces on the screen: finer near the car, longer at the horizon.
  z = camera_z + np.geomspace(near - camera_z, far - camera_z, slices + 1)
  x = np.interp(z, xs, ys)
  if (abs(x) > 30).any():
    return None

  def edge(a, d, width):
    return to_screen(a - half * width, d), to_screen(a + half * width, d)

  return RainbowRoad([(d, min(1., (1. - i / slices) * 3.), *edge(a, d, GLOW), *edge(a, d, 1.)) for i, (a, d) in enumerate(zip(x, z, strict=True))])
