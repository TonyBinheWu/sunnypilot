"""Where the car is on the map, for display only. Shared by the cockpit app and the device's own 3D scene."""
import math
import time

MAX_AGE = 2.5              # s a fix may be extrapolated
MAX_ACCURACY = 15.0        # m
MOVING = 2.0               # m/s for a usable course
STANDING = 6.0             # m the car may drift while it keeps its heading
SERVICES = ('gpsLocation', 'gpsLocationExternal', 'carState', 'livePose')


def distance(a, b):
  north = (a[0] - b[0]) * 111320
  return math.hypot(north, (a[1] - b[1]) * 111320 * math.cos(math.radians(a[0])))


class Heading:
  """GPS course while driving, the turn rate in between and below walking pace."""
  def __init__(self):
    self.value = self.at = self.position = self.fix = None

  def update(self, now, position, course, speed, yaw_rate, fix):
    dt = 0.0 if self.at is None else now - self.at
    self.at = now
    if not 0 <= dt < 1:
      self.value, dt = None, 0.0
    if self.value is not None and math.isfinite(yaw_rate):
      self.value += yaw_rate * dt
    if course is not None and speed >= MOVING:
      self.position = position
      if self.value is None:
        self.value = course
      elif fix != self.fix:  # once per fix, it does not say more when it is read again
        self.value += math.atan2(math.sin(course - self.value), math.cos(course - self.value)) * 0.35
    elif self.position is None or distance(position, self.position) > STANDING:
      self.value = None  # moved without a course: do not guess
    self.fix = fix
    if self.value is not None:
      self.value %= 2 * math.pi
    return self.value


def sample(sm, heading, latest_gps_source, gps_course):
  now, source = time.monotonic(), latest_gps_source(sm)
  if source is None:
    return None
  gps, fix = sm[source], sm.logMonoTime[source]
  if not 0 < gps.horizontalAccuracy <= MAX_ACCURACY:
    return None
  car = sm.valid['carState'] and sm.alive['carState']
  speed = max(0.0, float(sm['carState'].vEgo if car else gps.speed))
  yaw_rate = float(sm['livePose'].angularVelocityDevice.z) if sm.valid['livePose'] and sm.alive['livePose'] else 0.0
  course = gps_course(gps)
  value = heading.update(now, (gps.latitude, gps.longitude), None if course is None else math.radians(course), speed, yaw_rate, fix)
  if value is None:
    return None
  return {'lat': round(gps.latitude, 7), 'lon': round(gps.longitude, 7), 'heading': round(value, 4), 'speed': round(speed, 2),
          'yawRate': round(yaw_rate, 4) if math.isfinite(yaw_rate) else 0.0, 'fix': fix, 'time': now}


def snapshot(pose, now):
  if pose is None:
    return None
  age = now - pose['fix'] * 1e-9
  if not 0 <= age <= MAX_AGE or now - pose['time'] > 1:
    return None
  return {key: pose[key] for key in ('lat', 'lon', 'heading', 'speed', 'yawRate')} | {'age': round(age, 3)}
