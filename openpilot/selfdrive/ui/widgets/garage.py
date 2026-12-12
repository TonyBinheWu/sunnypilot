"""Original illustrative side profiles. No inference or driver-assistance input."""
from functools import lru_cache
from math import cos, sin, tau

import pyray as rl


def landscape(rect, day, vehicle):
  x, y, w, h = rect.x, rect.y, rect.width, rect.height

  def p(u, v):
    return rl.Vector2(x + u * w, y + v * h)

  rl.draw_rectangle_gradient_v(round(x), round(y), round(w), round(h),
                               (175, 219, 233, 255) if day else (17, 39, 65, 255),
                               (253, 238, 209, 255) if day else (78, 127, 151, 255))
  rl.draw_circle_v(p(.79, .42), h * .127, (255, 203, 109, 255) if day else (218, 243, 254, 255))
  for levels, color in (
    ((56, 43, 52, 47, 52, 39, 50, 60, 56, 49, 42, 46, 35), (127, 182, 198, 255) if day else (49, 89, 117, 255)),
    ((49, 56, 52, 59, 67, 64, 58, 54, 46, 54, 57, 52, 56), (82, 150, 157, 255) if day else (32, 67, 91, 255)),
    ((63, 56, 60, 67, 70, 76, 75, 73, 68, 65, 64, 57, 52), (46, 108, 120, 255) if day else (13, 44, 65, 255)),
  ):
    strip = [p(i / (len(levels) - 1), v) for i, level in enumerate(levels) for v in (level / 100, .8)]
    rl.draw_triangle_strip(strip, len(strip), color)
  rl.draw_rectangle_gradient_v(round(x), round(y+h*.79), round(w), round(h*.21),
                               (130, 180, 191, 255) if day else (41, 81, 106, 255),
                               (208, 226, 228, 255) if day else (18, 44, 64, 255))
  if vehicle:
    scale = min(w / 260, h / 115)
    for draw, args in profile(x + w * .5 - scale * 100, y + h * .91 - scale * 72, scale, vehicle):
      draw(*args)


@lru_cache(maxsize=1)
def profile(x, y, scale, vehicle):
  """Keep one CPU display list, including while the parent is scrolling."""
  commands = []
  # Vehicle points are paired from left to right, roof to sill.
  fast = vehicle == "EV6"
  boxy = vehicle == "EV9"
  roof = 17 if fast else 5 if boxy else 10
  pillar = 80 if fast else 68 if boxy else 72
  tail = 129 if fast else 179 if boxy else 166
  end = 186 if boxy else 181 if not fast else 174
  dark, glass = (11, 28, 41, 255), (35, 63, 80, 255)
  silver, white = (160, 191, 206, 255), (233, 245, 249, 255)

  def p(u, v):
    return rl.Vector2(x + scale*u, y + scale*v)

  def strip(color, *points):
    commands.append((rl.draw_triangle_strip, ([p(u, v) for u, v in points], len(points), color)))

  def line(a, b, color, stroke=1):
    commands.append((rl.draw_line_ex, (p(*a), p(*b), max(.8, stroke * scale), color)))

  commands.append((rl.draw_ellipse, (int(x+scale*100), int(y+scale*69), 103*scale, 5*scale, (4, 15, 32, 110))))
  strip(dark, (2, 46), (4, 61), (45, 38), (40, 63), (157, 34), (159, 63), (198, 43), (197, 58))
  strip(silver, (1, 50), (3, 58), (7, 40), (20, 59), (45, 33), (50, 57), (pillar, roof+2), (90, 57),
        (pillar+15, roof), (116, 57), (tail, roof+1), (149, 56), (end, 31 if fast else roof+4), (180, 57),
        (194, 34 if fast else 29), (197, 56), (198, 43), (199, 53))
  strip(white, (6, 41), (4, 47), (44, 33), (45, 45), (pillar, roof+2), (117, 41),
        (pillar+15, roof), (tail, 39), (tail, roof+1), (180, 36), (end, 31 if fast else roof+4), (194, 34))
  strip(dark, (46, 34), (51, 36), (pillar, roof+4), (86, 35), (pillar+14, roof+2), (124, 34),
        (tail, roof+3), (157, 33), (end-2, 32 if fast else roof+5), (end, 32))
  strip(glass, (55, 33), (57, 33.5), (pillar+2, roof+5), (90, 32), (101, roof+4), (98, 32))
  strip(glass, (106, roof+4), (104, 32), (tail-3, roof+5), (137, 31))
  if not fast:
    strip(glass, (tail-1, roof+5), (147, 31), (end-6, roof+7), (end-3, 30))
    line((pillar+10, roof-1), (tail-4, roof-1), dark, 1.6)
  strip((106, 151, 171, 255), (49, 48), (54, 57), (117, 52), (131, 57), (149, 44), (151, 55))
  line((51, 58), (147, 58), dark, 2)
  line((57, 56), (146, 54), white)
  line((100, 36), (99, 55), (82, 119, 143, 255), .65)
  for u in (86, 129):
    line((u, 39), (u+8, 39), dark, 1.6)
  line((60, 35), (66, 34), dark, 3)
  line((6, 43), (21, 42), dark, 3)
  line((5, 42), (18, 41), white, 1.8)
  line((4, 43), (4, 53 if boxy else 46), white, 2)
  line((181, 35), (195, 37), (239, 63, 57, 255), 3)
  if not fast:
    line((193, 36), (192, 47), (225, 52, 46, 255), 3)
  for cx in (36, 162):
    for radius, color in ((17, dark), (14.5, (32, 46, 57, 255)), (11.5, silver), (10, dark)):
      commands.append((rl.draw_circle_v, (p(cx, 55), radius * scale, color)))
    for i in range(5):
      a = tau * i / 5
      line((cx + 2*cos(a), 55 + 2*sin(a)), (cx + 9*cos(a+.38), 55 + 9*sin(a+.38)), silver, 3.2)
    commands.append((rl.draw_circle_v, (p(cx, 55), 3.2 * scale, white)))
  return tuple(commands)
