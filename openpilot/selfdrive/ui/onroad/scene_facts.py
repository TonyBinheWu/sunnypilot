"""Draws what the map tells about our road: walls of a bridge, zebra crossings and one hint. Display only."""
import numpy as np
import pyray as rl

from openpilot.selfdrive.ui.map_facts import SHOWN, far
from openpilot.selfdrive.ui.onroad.scene_tunnel import mix, tint

WALL, RAIL, THICK = 1.05, .14, .35     # m: height of the wall, of the rail on it, its depth
BAR, GAP, LONG = .45, .55, 3.2         # m of a zebra crossing
PALE, AMBER = 0xDFE7EE, 0xFFCF36
WORDS = {'elevated': 'Elevated road, {} left', 'bridge': 'Bridge, {} left'}


def quads(points, colors):
  """points: (n, 4, 2) on the screen."""
  rl.rl_draw_render_batch_active()
  rl.rl_disable_backface_culling()
  for (a, b, c, d), color in zip(points.tolist(), colors, strict=True):
    rl.draw_triangle(a, b, c, color)
    rl.draw_triangle(a, c, d, color)
  rl.rl_draw_render_batch_active()
  rl.rl_enable_backface_culling()


def draw_ground(camera, facts, model, night):
  """camera: RealityScene.world_camera(), facts: a MapFacts."""
  near_z, _, to_screen = camera
  path = (model.position.x, model.position.y) if model is not None and len(model.position.x) > 1 else None

  def way(z):
    return np.interp(z, *path) if path is not None else np.zeros(np.shape(z))

  if facts.zebras:
    left, right = facts.sides
    white = tint(mix(0xFDFEFE, 0xAEB8C0, night))
    for z in facts.zebras:
      x = np.arange(max(left, -9.) + .3, min(right, 9.) - BAR, BAR + GAP) + way(z)
      if z - LONG / 2 <= near_z or not len(x):
        continue
      a, b = z - LONG / 2, z + LONG / 2
      corners = np.stack([np.stack((x + dx, np.full(len(x), at), np.zeros(len(x))), axis=-1) for dx, at in ((0, a), (0, b), (BAR, b), (BAR, a))], axis=1)
      quads(to_screen(corners), [white] * len(x))
  if facts.bridge is not None:
    start, end, rise, *sides = facts.bridge
    first, last = max(start, near_z + .6), min(end, SHOWN)
    if last > first:
      share = np.linspace(0, 1, 15)
      z = first + (last - first) * (share ** 2 * .6 + share * .4)
      for side, x in zip((-1, 1), sides, strict=True):
        line = way(z) + x
        rows = [np.stack((line + side * out, z, np.full(len(z), height * rise)), axis=-1)
                for out, height in ((0, 0), (0, WALL), (0, WALL + RAIL), (THICK, WALL + RAIL))]
        points, colors = [], []
        for low, high, day, dark in ((0, 1, 0xAEB8C0, 0x3A4650), (1, 2, 0x7D8A95, 0x5B6A76), (2, 3, 0x93A0AA, 0x6D7D8A)):
          a, b = to_screen(rows[low]), to_screen(rows[high])
          points.append(np.stack((a[:-1], b[:-1], b[1:], a[1:]), axis=1)[::-1])
          for share_z in ((z[:-1] + z[1:]) / 2)[::-1]:
            colors.append(tint(mix(mix(day, dark, night), mix(0xD5DBDF, 0x15191D, night), min(.75, float(share_z) / SHOWN))))
        quads(np.concatenate(points), colors)


def icon(kind, x, y, size):
  """In a square of this size with its upper left corner at x, y."""
  def at(a, b):
    return rl.Vector2(x + a * size, y + b * size)

  def line(points, color, width=.09):
    for a, b in zip(points, points[1:], strict=False):
      rl.draw_line_ex(at(*a), at(*b), max(1.5, size * width), tint(color))
  if kind in ('bridge', 'elevated'):
    line(((0, .7), (1, .7)), PALE)
    line(((.12, .7), (.12, .95)), PALE)
    line(((.88, .7), (.88, .95)), PALE)
    line(((.1, .7), (.3, .42), (.5, .34), (.7, .42), (.9, .7)), PALE)
    line(((.5, .34), (.5, .7)), PALE)
  elif kind == 'exit':
    line(((.25, .95), (.25, .1)), PALE)
    line(((.25, .7), (.4, .42), (.85, .34)), PALE)
    line(((.65, .14), (.88, .33), (.7, .56)), PALE)
  elif kind == 'camera':
    rl.draw_rectangle_rounded(rl.Rectangle(x + .05 * size, y + .25 * size, .6 * size, .42 * size), .3, 4, tint(PALE))
    rl.draw_triangle(at(.68, .46), at(.95, .66), at(.95, .26), tint(PALE))
    line(((.35, .67), (.35, .95)), PALE)
  elif kind == 'rail':
    line(((.1, .15), (.9, .85)), AMBER, .15)
    line(((.9, .15), (.1, .85)), AMBER, .15)
  elif kind == 'rough':
    line(((0, .75), (.12, .6), (.25, .75), (.37, .9), (.5, .75), (.62, .6), (.75, .75), (.87, .9), (1, .75)), AMBER)
    for a, b in ((.22, .32), (.52, .2), (.8, .36)):
      rl.draw_circle_v(at(a, b), size * .08, tint(AMBER))


def draw_hint(rect, x, y, hint, font, metric, translate):
  """x, y: where its left end and its middle should be."""
  from openpilot.system.ui.lib.text_measure import measure_text_cached
  size, kind = max(13, round(rect.height * .062)), hint['kind']
  text = far(hint['distance'], metric)
  if kind in WORDS:
    text = translate(WORDS[kind]).format(text)
  elif hint.get('name'):
    text = hint['name'] + '  ' + text
  elif kind == 'camera' and hint.get('limit'):
    text = f"{round(hint['limit'] * (1 if metric else .621371))}   {text}"
  width, pad, high = measure_text_cached(font, text, size).x, size * .5, size * 1.5
  whole = width + size * 1.35 + 2 * pad
  left = min(max(x, rect.x + rect.width * .3), rect.x + rect.width * .86 - whole)
  top = max(rect.y + rect.height * .02, min(y - high / 2, rect.y + rect.height * .5))
  plate = rl.Color(0x33, 0x42, 0x4F, 230)
  rl.draw_rectangle_rounded(rl.Rectangle(left, top, whole, high), 1., 8, plate)
  icon(kind, left + pad, top + size * .25, size)
  rl.draw_text_ex(font, text, rl.Vector2(left + pad + size * 1.35, top + (high - size) / 2), size, 0, rl.WHITE)
  if lanes := hint.get('lanes'):
    step = size * 1.15
    rl.draw_rectangle_rounded(rl.Rectangle(left, top + high + size * .15, step * len(lanes) + pad, high), .3, 8, plate)
    for i, out in enumerate(lanes):
      at_x, at_y = left + pad / 2 + i * step + step * .5, top + high + size * .4
      color, thick = rl.WHITE if out != '0' else rl.Color(0x7F, 0x8E, 0x9A, 255), max(2., size * .12)

      def stroke(*points, at_x=at_x, at_y=at_y, color=color, thick=thick):
        for (a, b), (c, d) in zip(points, points[1:], strict=False):
          rl.draw_line_ex(rl.Vector2(at_x + a * size, at_y + b * size), rl.Vector2(at_x + c * size, at_y + d * size), thick, color)
      if out != '0':
        turn = 1 if out == '1' else -1  # 2: out to the left
        stroke((-.15 * turn, .95), (-.15 * turn, .6), (.25 * turn, .2))
        stroke((-.05 * turn, .12), (.28 * turn, .16), (.24 * turn, .48))
      else:
        stroke((0, .95), (0, .1))
        stroke((-.22, .34), (0, .08), (.22, .34))
