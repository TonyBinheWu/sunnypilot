"""Four driving styles for the FormosaPilot, sunnypilot and upstream cruise, chosen with the gap button, in the cockpit or on the settings page.

They are the four gap levels that exist already. Without DrivingStyles nothing changes: three of the levels keep the same 1.45 s there. With it each
has a time of its own. None is closer than the closest of before, and braking, its limits and the set speed are the same in all of them.
"""
from openpilot.cereal import log

PARAM = 'DrivingStyles'
Gap = log.LongitudinalPersonality
FOLLOW = {Gap.moreRelaxed: 2., Gap.relaxed: 1.7, Gap.standard: 1.45, Gap.aggressive: 1.25}  # s
STEP = .15       # s of following time per second: another style opens or closes the gap gently
READ = 1.        # s


class DrivingStyle:
  def __init__(self, params, dt):
    self.params, self.dt = params, dt
    self.on, self.since, self.value = False, READ, None

  def follow(self, personality, plain):
    """The time to keep to the vehicle ahead. plain: what this level has without styles."""
    self.since += self.dt
    if self.since >= READ:
      self.since = 0.
      self.on = self.params.get_bool(PARAM)
    target = FOLLOW.get(personality, plain) if self.on else plain
    if self.value is None:
      if not self.on:
        return plain
      self.value = target
    self.value += max(-STEP * self.dt, min(STEP * self.dt, target - self.value))
    value = self.value
    if not self.on and abs(value - plain) < 1e-6:
      self.value = None  # as if there had never been one
    return value
