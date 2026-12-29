"""An illustrated tunnel for the device's 3D scene: walls, lamps and portals moving past with the distance driven. Display only.

Its place comes from the installed map, its shape is not measured.
"""
from functools import cache

import numpy as np
import pyray as rl

FAR = 120.                             # m
HALF, HEIGHT, EDGE = 7.2, 5.6, 4.2     # half width, ceiling, top of the walls
TOP = HALF * .72
LAMPS = 12.                            # m between two lamps
# One cross section from the lower left over the ceiling to the lower right
SECTION = np.array([(-HALF, 0), (-HALF, 1.), (-HALF, 1.35), (-HALF, EDGE), (-HALF * .8, 5.2), (-TOP, HEIGHT),
                    (TOP, HEIGHT), (HALF * .8, 5.2), (HALF, EDGE), (HALF, 1.35), (HALF, 1.), (HALF, 0)])
# Sides of a ring by colour: walls, reflecting band, lower and upper part of the slope with the lamps, ceiling, floor
SIDES = ((0, 1), (2, 3), (8, 9), (10, 11), (1, 2), (9, 10), (3, 4), (7, 8), (4, 5), (6, 7), (5, 6), (11, 0))
RUNS = ((0, 4), (4, 2), (6, 2), (8, 2), (10, 1), (11, 1))


def mix(a, b, k):
  return sum(round((a >> s & 255) * (1 - k) + (b >> s & 255) * k) << s for s in (16, 8, 0))


def tint(rgb):
  return rl.Color(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255, 255)


@cache
def ring_colors(fog, glow):
  """Colours of RUNS for steps of 1/24 of haze and lamp light."""
  fog, lamp = fog / 24, glow / 24
  light = .30 + .55 * lamp
  wall = mix(mix(0x1C2831, 0x8FA3AE, light), 0x151E25, fog)
  roof = mix(mix(0x141C23, 0x55656F, light), 0x10171D, fog)
  slope = mix(wall, roof, .5)
  return tuple(map(tint, (wall, mix(mix(0x35515A, 0xD9F4EC, light), 0x22343A, fog), slope, mix(0xFFF0C4, 0x6E6A58, fog) if lamp > .55 else slope,
                          roof, mix(0x222C34, 0x3A4750, light))))


class TunnelView:
  def __init__(self):
    self.runs, self.points, self.pointer, self.ground = [], None, None, None

  def shape(self, camera, span, travel, night, outside, path=None):
    """camera as for the map. night: 0 to 1. outside: whether it is dark there."""
    self.runs, self.points, self.pointer, self.ground = [], None, None, None
    if span is None:
      return
    near_z, camera_z, to_screen = camera
    start, end = span
    near, far = max(start, near_z + .6), min(end, FAR)
    if far <= near:
      return

    def bend(z):
      if path is None or len(path[0]) < 2:
        return np.zeros(np.shape(z))
      return np.interp(z, path[0], path[1])

    quads, sizes, colors = [], [], []  # quads, and how many follow each other in one colour

    def add(points, color):
      quads.append(np.asarray(points, dtype=float).reshape(-1, 4, 3))
      sizes.append(len(quads[-1]))
      colors.append(tint(color))

    def flat(z, outline, color):
      shift = float(bend(z))
      add([(x + shift, z, h) for x, h in outline], color)

    if end >= FAR:
      flat(far, ((-HALF, 0), (-HALF, HEIGHT), (HALF, HEIGHT), (HALF, 0)), 0x10171D)
    else:
      sky = 0x1A2B3C if outside else 0xDDEBF2
      flat(end, ((-HALF, 0), (-HALF, EDGE), (HALF, EDGE), (HALF, 0)), sky)
      flat(end, ((-HALF, EDGE), (-TOP, HEIGHT), (TOP, HEIGHT), (HALF, EDGE)), sky)
    # Rings stay fixed to the road: they are cut at multiples of 3 m driven, further ahead at every second one
    marks = np.arange(np.ceil((near + travel) / 3), np.floor((far + travel) / 3) + 1) * 3 - travel
    marks = marks[(marks < 40) | (np.round((marks + travel) / 3) % 2 == 0)]
    cuts = np.r_[near, marks[(marks > near + .01) & (marks < far - .01)], far][::-1]
    rings = np.empty((len(cuts), len(SECTION), 3))
    rings[:, :, 0] = SECTION[:, 0] + bend(cuts)[:, None]
    rings[:, :, 1] = cuts[:, None]
    rings[:, :, 2] = SECTION[:, 1]
    first, second = np.array(SIDES).T
    walls = np.stack((rings[:-1][:, first], rings[:-1][:, second], rings[1:][:, second], rings[1:][:, first]), axis=2)
    middle = (cuts[:-1] + cuts[1:]) / 2
    lamps = .5 + .5 * np.cos((middle + travel) / LAMPS * 2 * np.pi)
    # In steps, so that the colours can be kept
    fog, glow = np.round(np.clip((middle - 8) / 70, 0, 1) * 24).astype(int).tolist(), np.round(lamps * 24).astype(int).tolist()
    quads.append(walls.reshape(-1, 4, 3))
    for f, g in zip(fog, glow, strict=True):
      colors.extend(ring_colors(f, g))
      sizes.extend(count for _, count in RUNS)
    if start > near_z + .6:  # its entrance from outside, rising with the distance
      grown = min(1., max(.05, (110 - start) / 35))
      hill, face = mix(0xA9BBB0, 0x24322C, night), mix(0xC4CCD0, 0x3B4750, night)
      for color, side, top in ((hill, 80., HEIGHT + 7.4 * grown), (face, 10.5, HEIGHT + 2 * grown)):
        for s in (-1, 1):
          flat(start, ((s * side, 0), (s * side, top), (s * HALF, top), (s * HALF, 0)), color)
          flat(start, ((s * HALF, EDGE), (s * TOP, HEIGHT), (s * TOP, top), (s * HALF, top)), color)
        flat(start, ((-TOP, HEIGHT), (-TOP, top), (TOP, top), (TOP, HEIGHT)), color)
      self.ground = float(to_screen(np.array([[0., start, 0.]]))[0, 1]), tint(hill)
    from openpilot.selfdrive.ui.onroad.scene_world import strip
    place = 0
    for size, color in zip(sizes, colors, strict=True):
      self.runs.append((6 * place, 6 * size - 1, color))
      place += size
    # The array has to stay as long as the pointer into it
    self.points = strip(to_screen(np.concatenate(quads)))
    self.pointer = rl.ffi.cast('Vector2 *', rl.ffi.from_buffer(self.points))

  def draw(self, rect, low):
    """low: colour at the lower edge of the scene."""
    if not self.runs:
      return
    if self.ground is not None:
      y, color = int(self.ground[0]), self.ground[1]
      rl.draw_rectangle_gradient_v(int(rect.x), y, int(rect.width), max(1, int(rect.y + rect.height) - y), color, low)
    rl.rl_draw_render_batch_active()
    rl.rl_disable_backface_culling()
    for first, count, color in self.runs:
      rl.draw_triangle_strip(self.pointer + first, count, color)
    rl.rl_draw_render_batch_active()
    rl.rl_enable_backface_culling()
