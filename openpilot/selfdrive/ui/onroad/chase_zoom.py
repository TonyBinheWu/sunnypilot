"""Local camera controls for the large-screen dynamic road view."""
from math import hypot

import pyray as rl


class ChaseZoom:
  def __init__(self):
    self.factor = 1.
    self.bounds = None
    self.buttons = []
    self.clear()

  def clear(self):
    self.fingers = {}
    self.distance = None
    self.button = None
    self.consumed = False

  def draw(self, rect, enabled, corner=None, shown=True):
    """corner: where the buttons start. Two fingers also work while they are not shown."""
    from openpilot.selfdrive.ui.device_design import tile

    self.bounds = rect if enabled else None
    self.buttons = []
    if not enabled:
      self.clear()
      return
    if not shown:
      return
    size = min(78., rect.height*.08, rect.width*.08)
    x, y = rect.x + rect.width - 30 - size*3.8, rect.y + rect.height - 120 - size
    if corner is not None:
      x, y = corner
    for index, (label, width) in enumerate((('-', 1), (f'{self.factor:.2f}×', 1.6), ('+', 1))):
      box = rl.Rectangle(x, y, width*size, size)
      self.buttons.append(box)
      tile(box, label, int(size*(.35 if index == 1 else .58)), index == 1)
      x += (width+.1)*size

  def hit(self, point):
    return next((i for i, box in enumerate(self.buttons) if rl.check_collision_point_rec(point, box)), None)

  def set_factor(self, value):
    self.factor = min(1.6, max(.6, value))

  def event(self, event):
    if not self.bounds:
      return False
    pos, slot = event.pos, event.slot
    if event.left_pressed:
      if not rl.check_collision_point_rec(pos, self.bounds):
        return False
      if not self.fingers:
        self.button = self.hit(pos)
        self.consumed = self.button is not None
      self.fingers[slot] = pos
      if len(self.fingers) == 2:
        self.consumed = True
        self.button = None
    if slot not in self.fingers:
      return False
    if event.left_released:
      start = self.fingers.pop(slot)
      handled = self.consumed
      if self.button is not None and self.hit(pos) == self.button and hypot(pos.x-start.x, pos.y-start.y) < 30:
        self.set_factor((self.factor-.1, 1., self.factor+.1)[self.button])
      self.distance = None
      if not self.fingers:
        self.clear()
      return handled
    if self.button is None:
      self.fingers[slot] = pos
    if len(self.fingers) == 2:
      a, b = self.fingers.values()
      distance = hypot(a.x-b.x, a.y-b.y)
      if self.distance is None:
        if distance >= 20:
          self.distance, self.initial = distance, self.factor
      else:
        self.set_factor(self.initial * distance/self.distance)
    return self.consumed
