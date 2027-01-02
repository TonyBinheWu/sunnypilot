"""One press of the web indicator button while driving: seven flashes, or as long as the lane change needs.

With until_changed it goes on until the lane change is done, so that there is time for a dashed line or for a vehicle from behind to pass. auto: nobody
pressed it, the car asked by itself (navigation/auto_lane_change.py). Then the lamp flashes for some seconds before the lane change is told about it.

Only decides how long the lamp is asked for. The lane change itself belongs to the driving software, which sees the lamp
like one of the lever.
"""
FLASHES = 7
LONGEST = 30.   # s, whatever happens
PATIENT = 90.   # s with until_changed
AUTO = 20.      # s that an automatic one waits for its lane change to begin
FIRST = 3.      # s that an automatic one only flashes
OVER = 1., 1.3  # m that the line came near and then is further away: it is the next one, we crossed it
NO_LAMP = 3.    # s until the first flash has to be seen
CHANGING = ('laneChangeStarting', 'laneChangeFinishing')


class DriveIndicator:
  def __init__(self, stamp, side, now, *, until_changed=False, auto=False):
    self.stamp, self.side, self.started = stamp, side, now
    self.request = f'web:{stamp}'
    self.flashes = 0
    self.lit = self.changing = False
    self.auto, self.until_changed = auto, until_changed or auto
    self.longest = PATIENT if self.until_changed else LONGEST
    self.lit_at = self.nearest = None

  def quiet(self, now):
    """The lane change does not know of the lamp yet."""
    return self.auto and (self.lit_at is None or now - self.lit_at < FIRST)

  def crossed(self, line):
    """Whether the driver went over the line by himself. line: m from our middle to the one on that side or None."""
    if line is None:
      return False
    self.nearest = abs(line) if self.nearest is None else min(self.nearest, abs(line))
    return self.nearest < OVER[0] and abs(line) - self.nearest > OVER[1]

  def update(self, now, lamp, lane=None, *, steering=True, line=None):
    """lamp: 'dark', the lit side or anything else. lane: (state, direction) of a fresh driving model. steering: openpilot steers, else
    there is no lane change to wait for. Returns why it ends."""
    if lamp not in ('dark', self.side):
      return 'driver_override' if lamp in ('left', 'right', 'both') else 'lamp_feedback_missing'
    if self.lit and lamp == 'dark':
      self.flashes += 1
    self.lit = lamp == self.side
    if self.lit and self.lit_at is None:
      self.lit_at = now
    if lane is not None:
      state, direction = lane
      if state == CHANGING[0] and direction == self.side:
        self.changing = True
      elif self.changing:
        return 'lane_change_done'  # over the line, given up or taken over by the driver
      elif self.crossed(line):
        return 'lane_change_done'
    if now - self.started >= self.longest:
      return 'time_over'
    if self.auto and not self.changing and (not steering or now - self.started >= AUTO):
      return 'not_possible'
    if not self.flashes and not self.lit and now - self.started >= NO_LAMP:
      return 'lamp_feedback_missing'
    if self.flashes >= FLASHES and not self.changing and not (self.until_changed and steering):
      return 'flashes_done'
    return None

  @property
  def report(self):
    return {'stamp': self.stamp, 'side': self.side, 'flashes': self.flashes, 'changing': self.changing,
            'untilChanged': self.until_changed, 'auto': self.auto}
