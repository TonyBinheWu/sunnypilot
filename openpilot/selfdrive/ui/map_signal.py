"""Joins the place of a traffic light from the map with what the camera sees. Display only, never read by the planner.

The map knows where a light stands, only the camera knows its color. Before the camera finds it, it stands there grey. Then the same one
lights up. Where the map has none the camera counts alone, about every sixth light is missing in the map. Only on a motorway without any light
what looks like one is left out: tail lamps and signs above the road.
"""
from openpilot.selfdrive.navigation.road_signals import SignalReader
from openpilot.selfdrive.ui.signal_hold import LAMPS, main_color

SHOWN = 200.          # m from which the distance is told
STANDS = 95.          # m from which it is drawn on the road
PASSED = 4.           # m
HEIGHT, BESIDE = 5.2, 4.2  # m above the road and to the right of our way
SAME, FRACTION = 25., .35  # m that the camera and the map may disagree about the distance
GLIDE = 1.5           # s in which a jump of the distance is made up for


class MapSignal:
  def __init__(self, reader=None):
    self.reader = reader or SignalReader()
    self.distance = self.last = None

  def update(self, now, speed, rows, hint, lamp, planner=0, path=None):
    """rows, hint and lamp as SignalHold returns them. path(z): our way to the right. Returns them joined, and the metres to the light or None."""
    ahead, highway = self.reader.read(now, speed)
    dt = 0. if self.last is None else now - self.last
    self.last = now
    if ahead is None or ahead > SHOWN + 60:
      self.distance = None
    elif self.distance is None or not 0 <= dt < 1. or abs(ahead - self.distance) > 30:
      self.distance = ahead
    else:
      moved = self.distance - speed * dt
      self.distance = moved + (ahead - moved) * min(1., dt / GLIDE)
    if highway and planner != 1:
      return (), None, None, None
    d = self.distance
    if d is None or not PASSED < d <= SHOWN:
      return rows, hint, lamp, None
    if d > STANDS:
      return rows, hint, lamp, d
    ours, others = [], []
    for row in rows:
      placed = not isinstance(row[0], str)
      (ours if not placed or abs(row[0] - d) < max(SAME, FRACTION * d) else others).append(row)
    color = main_color(ours) if ours else hint[1] if hint else None
    if color in (None, 'unknown') and lamp in LAMPS and (ours or hint):
      color = lamp
    horizontal = ours[0][3] if ours else hint[0] if hint else True
    x = BESIDE + (path(d) if path is not None else 0.)
    return (*others, (round(d * 2) / 2, round(x, 1), HEIGHT, bool(horizontal), color or 'unknown', LAMPS.get(color, .5))), None, lamp, d


def told(distance, metric=True):
  """The distance in words, in steps so that the number does not run."""
  if distance is None:
    return ''
  value, step = (distance, 10 if distance >= 20 else 5) if metric else (distance * 3.28084, 50)
  return f'{max(step, round(value / step) * step):.0f} ' + ('m' if metric else 'ft')
