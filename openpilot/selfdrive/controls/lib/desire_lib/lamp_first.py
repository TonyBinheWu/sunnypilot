"""The turn signal before a lane change that only the route asks for: first the lamp, then the car moves."""
from openpilot.common.realtime import DT_MDL

LIT_S = 2.      # s that the lamp is seen flashing before the car moves
WAIT_S = 5.     # s for the lamp to come on. Without it the driver has to start the change
BLOCKED_S = .5  # s that the lane may be lost in between


class LampFirst:
  def __init__(self, supported=False):
    self.supported = self.enabled = supported
    self.reset()

  def reset(self):
    self.side, self.pending, self.refused = None, False, False
    self.waited = self.lit = self.blocked = 0.

  def update(self, side, asks, clear, lit):
    """side: that the route wants, asks: the change could start now, clear: and it still can, lit: side that the car shows for us.

    Returns True when the change may start. Meanwhile pending asks the car for the lamp."""
    if side != self.side:
      self.reset()
      self.side = side
    self.lit = self.lit + DT_MDL if side is not None and lit == side else 0.  # before an exit it is lit already
    if side is None or self.refused or not (self.pending or asks):
      return False
    self.pending = True
    self.waited += DT_MDL
    self.blocked = 0. if clear else self.blocked + DT_MDL
    if self.blocked >= BLOCKED_S - 1e-6:
      lit_for = self.lit
      self.reset()
      self.side, self.lit = side, lit_for
    elif self.lit >= LIT_S - 1e-6 and clear:
      self.reset()
      return True
    elif self.waited >= WAIT_S and not self.lit:
      self.pending, self.refused = False, True
    return False
