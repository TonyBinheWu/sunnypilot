"""Shared mark. The build spinner must work before fonts or Params are built."""
import pyray as rl


def mark(x, y, size, color, sun):
  def p(a, b):
    return rl.Vector2(x + size * a, y + size * b)

  for row, end in ((.13, 1.), (.44, .76)):
    start = .34 - .42 * row
    rl.draw_triangle_strip([p(start, row), p(start-.09, row+.2), p(end, row), p(end-.09, row+.2)], 4, color)
  rl.draw_triangle_strip([p(.024, .75), p(-.045, .93), p(.30, .75), p(.22, .93)], 4, color)
  rl.draw_circle_v(p(.81, .81), size*.115, sun)
