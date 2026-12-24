"""Small native driving instruments. Coordinates are relative to the road viewport."""
import pyray as rl


def graphics_card(rect, active, *, compact, right, size=1.):
  base = min(rect.height / 240, 1. if compact else 2.25)
  scale = base * size
  x, y = right - 44*scale, rect.y + 10*base  # grows to the left and down
  ink = (92, 242, 171, 255) if active else (185, 203, 218, 240)
  bg = (7, 21, 34, 228)

  def box(a, b, w, h, color, radius=.25):
    rl.draw_rectangle_rounded(rl.Rectangle(x+a*scale, y+b*scale, w*scale, h*scale), radius, 6, color)

  box(0, 0, 44, 30, bg, .52)
  box(6, 6, 2, 18, ink)
  box(8, 7, 28, 15, ink)
  box(9.6, 8.6, 24.8, 11.8, bg)
  box(13, 22, 13, 2, ink)
  for center in (16, 28):
    box(center-4.6, 9.9, 9.2, 9.2, ink, 1.)
    box(center-3, 11.5, 6, 6, bg, 1.)
    box(center-1, 13.5, 2, 2, ink, 1.)
  if active:
    box(32, 18, 10, 10, bg, 1.)
    box(34, 20, 6, 6, ink, 1.)
