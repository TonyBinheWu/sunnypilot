"""Where the car is along its route: the next turn, whether it left the route, and how it goes on without GPS."""
import bisect
import math

DEGREE = 111319.49     # m
OFF_ROUTE = 25.        # m beside the route
FAR_OFF = 25.          # m more, hardly any doubt. Still not from one position alone, a single one can be far off
MOVING = 1.            # m/s, below it a position that wanders is no way
WRONG_WAY = 100.       # degrees between our course and the route
BEHIND, AHEAD = 60., 400.  # m around the last place that are looked at first
REJOIN = 15.           # m to the route to go on at a later part of it
BLIND = 14000.         # m driven on without GPS, the Hsuehshan tunnel has 12.9 km


def turn(a, b):
  return abs((a - b + 180.) % 360. - 180.)


class Progress:
  """steps: the points (latitude, longitude) of every step. One step begins where the last one ended."""
  def __init__(self, steps):
    lat = steps[0][0][0]
    self.origin, self.wide = steps[0][0], DEGREE * math.cos(math.radians(lat))
    self.points, self.length, self.ends = [], [0.], []
    for step in steps:
      for point in step:
        p = self._local(point)
        if not self.points:
          self.points.append(p)
          continue
        way = math.dist(p, self.points[-1])
        if way > .05:
          self.points.append(p)
          self.length.append(self.length[-1] + way)
      self.ends.append(self.length[-1])
    self.along, self.blind = 0., 0.
    self.off = self.wrong = 0       # updates in a row
    self.distance = 0.              # m beside the route
    # A route begins on the nearest road. From a car park it can be far away until we get there
    self.joined, self.closest = False, math.inf

  def _local(self, point):
    return (point[0] - self.origin[0]) * DEGREE, (point[1] - self.origin[1]) * self.wide

  @property
  def total(self):
    return self.length[-1]

  @property
  def step(self):
    """The last step has no way of its own, it is the arrival."""
    return min(bisect.bisect_right(self.ends, self.along + .01), len(self.ends) - 1)

  @property
  def in_step(self):
    """m driven in the current step."""
    step = self.step
    return self.along - (self.ends[step - 1] if step else 0.)

  def _nearest(self, p, course, begin, end):
    """(cost, distance beside, m along, angle to our course) of the best place between two lengths."""
    best = None
    first = max(0, bisect.bisect_right(self.length, begin) - 1)
    for i in range(first, len(self.points) - 1):
      if self.length[i] > end:
        break
      a, b, way = self.points[i], self.points[i + 1], self.length[i + 1] - self.length[i]
      north, east = b[0] - a[0], b[1] - a[1]
      t = min(1., max(0., ((p[0] - a[0]) * north + (p[1] - a[1]) * east) / (way * way)))
      beside = math.hypot(p[0] - a[0] - north * t, p[1] - a[1] - east * t)
      angle = None if course is None else turn(course, math.degrees(math.atan2(east, north)))
      cost = beside + (0. if angle is None else 30. if angle > 100. else 10. if angle > 60. else 0.)
      if best is None or cost < best[0] - .01:
        best = cost, beside, self.length[i] + way * t, angle
    return best

  def update(self, lat, lon, course=None, speed=0.):
    """A new position. course in degrees or None while it is not known."""
    p = self._local((lat, lon))
    reach = AHEAD + 5. * speed + self.blind * .2
    found = self._nearest(p, course, self.along - BEHIND, self.along + reach)
    if found is None or found[1] > OFF_ROUTE:
      # A shortcut or a parallel road can bring us back further on
      later = self._nearest(p, course, self.along, self.total)
      if later is not None and later[1] < REJOIN and (later[3] is None or later[3] < 60.):
        found = later
    self.blind = 0.
    if found is None:  # a route without a length
      self.distance = math.hypot(*p)
      return
    _, self.distance, along, angle = found
    self.joined |= self.distance <= OFF_ROUTE
    self.closest = min(self.closest, self.distance)
    limit = OFF_ROUTE if self.joined else self.closest + OFF_ROUTE
    if self.distance <= limit:
      self.off = 0
    elif speed > MOVING:
      self.off += 2 if self.distance > limit + FAR_OFF else 1
    self.wrong = self.wrong + 1 if self.joined and angle is not None and angle > WRONG_WAY and speed > 3. else 0
    if self.distance <= OFF_ROUTE:
      self.along = along

  def coast(self, way):
    """Go on along the route by our own speed. False when that has become too uncertain."""
    if not 0. <= way < 200. or self.blind + way > BLIND or self.off:
      return False
    self.blind += way
    self.along = min(self.total, self.along + way)
    return True

  @property
  def lost(self):
    """The route no longer fits what the driver does."""
    return self.off >= 3 or self.wrong >= 4

  def place(self):
    """Latitude and longitude on the route."""
    i = min(max(0, bisect.bisect_right(self.length, self.along) - 1), max(0, len(self.points) - 2))
    if len(self.points) < 2:
      return self.origin
    a, b, way = self.points[i], self.points[i + 1], self.length[i + 1] - self.length[i]
    t = min(1., max(0., (self.along - self.length[i]) / way))
    return self.origin[0] + (a[0] + (b[0] - a[0]) * t) / DEGREE, self.origin[1] + (a[1] + (b[1] - a[1]) * t) / self.wide
