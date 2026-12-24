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


def speed_cluster(rect, layout, metric, number, distance):
  from openpilot.selfdrive.ui.device_design import caption

  compact = rect.width < 1000
  s = min(rect.height / 240, rect.width / 300, 1. if compact else 2.65)
  width = 96*s
  height = (126 if compact else 150)*s
  x = rect.x + 7*s
  y = rect.y + rect.height - height - 8*s if compact else rect.y + (rect.height-height)*.5
  white, mint = (248, 252, 255, 255), (102, 239, 220, 255)
  muted = (171, 193, 208, 255)
  def area(a, b, w, h):
    return rl.Rectangle(x+a*s, y+b*s, w*s, h*s)

  def label(box, text, size, color):
    caption(box, text, size*s, rl.Color(*color), centered=True)

  def adjust(key, axis):
    return max(-2, min(2, (layout['hud_'+axis]+layout[key+'_'+axis])/s))

  rl.draw_rectangle_rounded(rl.Rectangle(x, y, width, height), .32, 8, (6, 19, 32, 195))
  sx, sy = adjust('speed', 'x'), adjust('speed', 'y')
  speed_size = min(50, layout['speed_font'] * (.67 if compact else .45))
  label(area(2+sx, 1+sy, 92, 53), number('speedKph'), speed_size, white)
  label(area(3+sx, 53+sy, 90, 16), 'km/h' if metric else 'mph', 14, muted)
  rl.draw_rectangle_rounded(area(10, 72, 76, 1), .9, 4, (177, 213, 233, 64))
  dx, dy = adjust('cruise', 'x'), adjust('cruise', 'y')
  limit, cruise = number('limitKph'), number('cruiseKph')
  size = min(22, layout['cruise_font'] * (.55 if compact else .38))
  # Limit sign and cruise dial remain distinguishable without colour.
  rl.draw_rectangle_rounded(area(5+dx, 79+dy, 40, 40), 1., 12, (247, 75, 70, 255) if limit != '—' else muted)
  rl.draw_rectangle_rounded(area(8+dx, 82+dy, 34, 34), 1., 12, white)
  label(area(6+dx, 80+dy, 38, 38), limit, size, (8, 22, 35, 255))
  dial = mint if cruise != '—' else muted
  rl.draw_rectangle_rounded(area(50+dx, 79+dy, 41, 40), .48, 6, (24, 54, 67, 240))
  center = rl.Vector2(x+(70.5+dx)*s, y+(94+dy)*s)
  rl.draw_ring(center, 7*s, 9*s, 180, 360, 16, dial)
  rl.draw_line_ex(center, rl.Vector2(center.x+4.5*s, center.y-5*s), 2*s, dial)
  label(area(50+dx, 94+dy, 41, 24), cruise, size, dial)
  if not compact and distance is not None:
    label(area(0, 123, 96, 22), f'{distance:.0f} m' if metric else f'{distance * 3.28084:.0f} ft', 15, muted)
