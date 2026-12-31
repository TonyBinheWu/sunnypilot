"""Draws which places around us are taken: below every vehicle, what stands beside the road, and why a lane change waits. Display only.

The cockpit does the same in carrot/web/src/features/cockpit/surroundings.js.
"""
from math import cos, pi, sin

import numpy as np
import pyray as rl

from openpilot.selfdrive.controls.radar_constants import RADAR_TO_CAMERA
from openpilot.selfdrive.ui.onroad.scene_tunnel import mix

AMBER = 0xFFB02E
ROOM, LINE = .5, .07        # m around a body that its place is larger, half the width of its outline
STONE = (0xB9C1C8, 0x79838C), (0x98A2AB, 0x59636C)  # top and sides, by day and night
BLOCK = .5, .7, .85         # m: half the width and length of what stands, its height
HOLD = -9., 14.             # m of the line that is not crossed
HOLD_HALF = .13
COMING_HALF = 1.            # m
FAR, FADE = 48., 14.        # m where the marks end


def tint(rgb, alpha=255):
  return rl.Color(rgb >> 16 & 255, rgb >> 8 & 255, rgb & 255, alpha)


def outline(half, wide, corner=.7, steps=3):
  """(along, across) of a rectangle with round corners."""
  rows = []
  for start, (a, b) in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
    for i in range(steps + 1):
      t = (start + i / steps) * pi / 2
      rows.append((a * (half - corner) + corner * cos(t), b * (wide - corner) + corner * sin(t)))
  return rows


def draw_taken(face, z, x, pose, half, width, shown, night):
  """The place that a vehicle covers, with some room for what the sensors are off."""
  strength = shown * max(0., min(1., (FAR - abs(z)) / FADE))
  if strength <= .02:
    return
  s, c = sin(pose), cos(pose)

  def at(row):
    r, w = row
    return x + s * r + c * w, z + c * r - s * w, .015
  a, b = half + ROOM, width + ROOM
  corner = min(.7, b * .9)
  inner, outer = outline(a - LINE, b - LINE, corner), outline(a + LINE, b + LINE, corner)
  face('vehicle', [at(row) for row in inner], tint(AMBER, int((44 + 14 * night) * strength)))
  for i in range(len(outer)):
    j = (i + 1) % len(outer)
    face('vehicle', [at(outer[i]), at(outer[j]), at(inner[j]), at(inner[i])], tint(AMBER, int(150 * strength)))


def draw_still(face, rows, ahead, near_z, night, seen=()):
  """Low grey blocks. Nothing is said about what they are. seen: (forward from the camera, right) of what is drawn as a vehicle."""
  wide, long, high = BLOCK
  top, sides = (mix(*pair, night) for pair in STONE)
  for d, x in sorted(rows, reverse=True):
    z = d + RADAR_TO_CAMERA + ahead
    if z < near_z + long or any(abs(z - a) < 2.6 and abs(x - b) < 1.4 for a, b, *_ in seen):
      continue
    fade = max(0., min(1., (FAR - z) / FADE))
    if fade <= .02:
      continue
    low = [(x - wide, z - long), (x + wide, z - long), (x + wide, z + long), (x - wide, z + long)]
    inside = 1 if x < 0 else 0  # the side that faces us
    a, b = (low[1], low[2]) if inside else (low[0], low[3])
    face('vehicle', [(*a, 0.), (*b, 0.), (*b, high), (*a, high)], tint(sides, int(235 * fade)))
    face('vehicle', [(*low[0], 0.), (*low[1], 0.), (*low[1], high), (*low[0], high)], tint(sides, int(255 * fade)))
    face('vehicle', [(*p, high) for p in low], tint(top, int(255 * fade)))


def draw_hold(face, hold, model, ahead, near_z, night):
  """The line that is not crossed now, and the way of who comes up from behind."""
  side = 1 if hold['side'] == 'right' else -1
  if model is None or len(model.laneLines) < 4:
    return
  line = model.laneLines[2 if side > 0 else 1]
  if len(line.x) < 2 or model.laneLineProbs[2 if side > 0 else 1] < .3:
    return

  def at(d):
    return float(np.interp(max(d, line.x[0]), line.x, line.y))
  first, last = max(near_z, HOLD[0] + ahead), HOLD[1] + ahead
  steps = np.linspace(first, last, 7)
  for i, (a, b) in enumerate(zip(steps, steps[1:], strict=False)):
    fade = 1. if i < 3 else 1. - (i - 3) / 3
    face('vehicle', [(at(a) - HOLD_HALF, a, .02), (at(a) + HOLD_HALF, a, .02), (at(b) + HOLD_HALF, b, .02), (at(b) - HOLD_HALF, b, .02)],
         tint(AMBER, int(245 * fade)))
  if hold.get('at'):
    front, start = -4.7 + RADAR_TO_CAMERA + ahead, max(near_z, hold['at'][0] + 2.3 + RADAR_TO_CAMERA + ahead)
    if front - start > .5:
      x = at(0.) + side * 1.7
      w = COMING_HALF
      face('vehicle', [(x - w, start, .012), (x + w, start, .012), (x + w * .6, front, .012), (x - w * .6, front, .012)],
           tint(AMBER, int(62 + 20 * night)))


def draw_lanes(right, top, s, value, hold, theme):
  """How many lanes go our way, ours in blue when it is known. Returns its width."""
  own, count = value
  wide, high, gap = 13 * s, 17 * s, 3.5 * s
  whole = count * wide + (count - 1) * gap
  x = right - whole
  rl.draw_rectangle_rounded(rl.Rectangle(x - 7 * s, top - 6 * s, whole + 14 * s, high + 12 * s), .35, 8, tint(theme[0], 225))
  for i in range(count):
    box = rl.Rectangle(x + i * (wide + gap), top, wide, high)
    rl.draw_rectangle_rounded(box, .3, 6, tint(0x3B8CFF if i + 1 == own else theme[1]))
    if hold and own and i + 1 == own + (1 if hold['side'] == 'right' else -1):
      rl.draw_rectangle_rounded_lines_ex(box, .3, 6, 2 * s, tint(AMBER))
  return whole + 14 * s
