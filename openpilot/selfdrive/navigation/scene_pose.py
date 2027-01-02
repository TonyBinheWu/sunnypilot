"""Where the car is on the map, for display only. Shared by the cockpit app and the device's own 3D scene."""
import math
import time

from openpilot.selfdrive.navigation.position_filter import PositionFilter

MAX_AGE = 2.5              # s a fix may be extrapolated
MAX_ACCURACY = 15.0        # m
ROUGH = 2.5                # m, a better fix knows more than the map does
MOVING = 2.0               # m/s for a usable course
STANDING = 25.0            # m a fix may be off before the car has moved without us noticing
UNSEEN = 500.0             # m driven too slowly for a course
BLIND = 1500.0             # m driven on without a usable fix, below a viaduct or between high buildings
DEGREE = 111319.49         # m
SERVICES = ('gpsLocation', 'gpsLocationExternal', 'carState', 'livePose')


def distance(a, b):
  north = (a[0] - b[0]) * 111320
  return math.hypot(north, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


class Heading:
  """GPS course while driving, the turn rate in between and below walking pace. Goes on for a while without a fix."""
  def __init__(self, roads=None):
    """roads: road_match.RoadMatch or None."""
    self.roads = roads
    self.value = self.at = self.position = self.fix = None
    self.moved = 0.0          # m since the last course
    self.place = None         # latitude, longitude and their time, moved on by ourselves without a fix
    self.blind = 0.0          # m since the last fix
    self.filter = PositionFilter()

  def update(self, now, position, course, speed, yaw_rate, fix):
    dt = 0.0 if self.at is None else now - self.at
    self.at = now
    if not 0 <= dt < 1:
      self.value, dt = None, 0.0
    if self.value is not None and math.isfinite(yaw_rate):
      self.value += yaw_rate * dt
    self.moved += speed * dt
    if course is not None and speed >= MOVING:
      self.position, self.moved = position, 0.0
      if self.value is None:
        self.value = course
      elif fix != self.fix:  # once per fix, it does not say more when it is read again
        self.value += math.atan2(math.sin(course - self.value), math.cos(course - self.value)) * 0.35
    elif self.position is None or self.moved > UNSEEN or distance(position, self.position) > STANDING + 1.2 * self.moved:
      self.value = None  # moved without a course: do not guess
    self.fix = fix
    if self.value is not None:
      self.value %= 2 * math.pi
    self.place = None if self.value is None or fix is None else (*position, fix * 1e-9)
    self.blind = 0.0
    return self.value

  def improve(self, now, position, accuracy, course, speed, yaw_rate, fix):
    """After update(): the position at the time of the fix with the speed and the turn rate taken into account."""
    if self.value is None:
      self.filter.reset()
      return position
    self.filter.move(now, speed, yaw_rate if math.isfinite(yaw_rate) else 0.0)
    if (seen := fix * 1e-9) != self.filter.fixed:
      self.filter.see(now, position, accuracy, course if speed >= MOVING else None, speed, seen)
    if not self.filter.ready:
      return position
    if accuracy >= ROUGH:
      self._on_road(now, speed)
    better = self.filter.place_at(min(max(now - seen, 0.0), 1.0), speed)
    if distance(better, position) > max(3 * accuracy, STANDING):  # never far from what the receiver says
      self.filter.reset()
      return position
    self.place = (*better, seen)
    return better

  def _on_road(self, now, speed):
    if self.roads is not None and (aside := self.roads.update(now, *self.filter.place, self.filter.heading, speed)) is not None:
      self.filter.see_road(aside)

  def coast(self, now, speed, yaw_rate):
    """Latitude and longitude from our own speed and turn rate since the last fix, or None."""
    if self.place is None or self.value is None or not math.isfinite(speed) or not 0 <= now - self.place[2] < 3 or self.blind > BLIND:
      self.place = None
      return None
    if self.filter.ready and math.isfinite(yaw_rate) and 0 <= now - self.at < 1:
      self.filter.move(now, speed, yaw_rate)
      if self.filter.ready:
        self.value, self.place = self.filter.heading, (*self.filter.place, now)
        self.moved += abs(speed) * (now - self.at)
        self.blind += abs(speed) * (now - self.at)
        self.at = now
        return self.place[:2]
    if math.isfinite(yaw_rate) and 0 <= now - self.at < 1:
      self.value = (self.value + yaw_rate * (now - self.at)) % (2 * math.pi)
    lat, lon, since = self.place
    way = speed * (now - since)
    self.place = (lat + math.cos(self.value) * way / DEGREE, lon + math.sin(self.value) * way / (DEGREE * math.cos(math.radians(lat))), now)
    self.moved += abs(way)  # backwards as well
    self.blind += abs(way)
    self.at = now
    return self.place[:2]


def sample(sm, heading, latest_gps_source, gps_course):
  now, source = time.monotonic(), latest_gps_source(sm)
  car = sm.valid['carState'] and sm.alive['carState']
  yaw_rate = float(sm['livePose'].angularVelocityDevice.z) if sm.valid['livePose'] and sm.alive['livePose'] else 0.0
  if source is None or not 0 < sm[source].horizontalAccuracy <= MAX_ACCURACY:
    # The map must not come and go with the reception
    speed = max(0.0, float(sm['carState'].vEgo)) if car else math.nan
    place = heading.coast(now, speed, yaw_rate)
    return None if place is None else pose_row(*place, heading.value, speed, yaw_rate, int(now * 1e9), now) | {'estimated': True}
  gps, fix = sm[source], sm.logMonoTime[source]
  speed = max(0.0, float(sm['carState'].vEgo if car else gps.speed))
  course = gps_course(gps)
  value = heading.update(now, (gps.latitude, gps.longitude), None if course is None else math.radians(course), speed, yaw_rate, fix)
  place = heading.improve(now, (gps.latitude, gps.longitude), gps.horizontalAccuracy, None if course is None else math.radians(course), speed, yaw_rate, fix)
  return None if value is None else pose_row(*place, value, speed, yaw_rate, fix, now)


def pose_row(lat, lon, heading, speed, yaw_rate, fix, now):
  return {'lat': round(lat, 7), 'lon': round(lon, 7), 'heading': round(heading, 4), 'speed': round(speed, 2),
          'yawRate': round(yaw_rate, 4) if math.isfinite(yaw_rate) else 0.0, 'fix': fix, 'time': now}


def snapshot(pose, now):
  if pose is None:
    return None
  age = now - pose['fix'] * 1e-9
  if not 0 <= age <= MAX_AGE or now - pose['time'] > MAX_AGE:
    return None
  return {key: pose[key] for key in ('lat', 'lon', 'heading', 'speed', 'yawRate')} | {'age': round(age, 3), 'estimated': pose.get('estimated') is True}
