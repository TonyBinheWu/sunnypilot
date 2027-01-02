"""The cockpit's map from the first second: the place where the car was parked, then the first position of any receiver.

Display only and only for the map of the cockpit. Routes, speed limits, tunnels and the bends ahead keep waiting for a position
of this drive. The file stays on the device.
"""
import json
import math
import os
from pathlib import Path
import time

from openpilot.selfdrive.navigation import scene_pose

FILE = Path(os.environ.get('CARROT_DATA_DIR', '/data/carrot')) / 'state/last_place.json'
STILL = 10.0       # s of standing after which a place is kept without P as well
ON_THE_WAY = 60.0, 300.0  # s and m after which a place is kept while driving too: the power may be cut before the car has stood for long
ROUGH = 100.0      # m, a position that is too bad to drive by still tells the part of the town
APART = 3.0        # m to the kept place, less is not worth a write
UNKNOWN = 300.0    # m driven without a position after which the kept place only tells the part of the town
SAME = 40.0        # m between the kept place and the first position for the car to stand as it was left
VEHICLE_AGE = 2.5  # s
VEHICLE_ACCURACY = 8.0  # m, the car does not tell


def is_rough(path=FILE):
  """Whether the car went on from the kept place without anybody knowing where."""
  try:
    return json.loads(Path(path).read_text()).get('rough') is True
  except (OSError, ValueError, AttributeError):
    return False


def read_place(path=FILE):
  """(latitude, longitude, heading) or None."""
  try:
    value = json.loads(Path(path).read_text())
    lat, lon, heading = (float(value[k]) for k in ('lat', 'lon', 'heading'))
  except (OSError, ValueError, KeyError, TypeError):
    return None
  return (lat, lon, heading) if all(map(math.isfinite, (lat, lon, heading))) and abs(lat) <= 85 and abs(lon) <= 180 and (lat or lon) else None


class PlaceKeeper:
  """Writes where the car stands, and now and then where it drives. It stays when the car went on without anybody knowing where, marked as rough."""
  def __init__(self, path=FILE):
    self.path, self.kept = Path(path), read_place(path)
    self.still, self.blind, self.at, self.written = None, 0.0, None, -math.inf

  def update(self, now, pose, speed, park):
    dt = 0.0 if self.at is None else min(max(now - self.at, 0.0), 1.0)
    self.at = now
    if not math.isfinite(speed):
      return
    if pose is None:
      self.blind += speed * dt
      if self.blind > UNKNOWN and self.kept is not None:
        self._write(self.kept, now, rough=True)
        self.kept = None
      return
    self.blind = 0.0
    if speed > .1:
      self.still = None
      place = pose['lat'], pose['lon'], pose['heading']
      if now - self.written > ON_THE_WAY[0] and (self.kept is None or scene_pose.distance(self.kept, place) > ON_THE_WAY[1]):
        self._write(place, now)
        self.kept = place
      return
    self.still = now if self.still is None else self.still
    place = pose['lat'], pose['lon'], pose['heading']
    if now - self.still < (1.0 if park else STILL):
      return
    if self.kept is not None and scene_pose.distance(self.kept, place) < APART and abs(math.sin((self.kept[2] - place[2]) / 2)) < .05:
      return
    self._write(place, now)
    self.kept = place

  def _write(self, place, now, rough=False):
    self.written = now
    self.path.parent.mkdir(parents=True, exist_ok=True)
    temporary = self.path.with_suffix('.tmp')
    with temporary.open('w') as f:
      json.dump(dict(zip(('lat', 'lon', 'heading'), place, strict=True)) | ({'rough': True} if rough else {}), f)
      f.flush()
      os.fsync(f.fileno())
    os.replace(temporary, self.path)


def vehicle_position(sm, now):
  """(latitude, longitude, course or None, time in ns) of the car's own receiver, or None."""
  if not (sm.valid['carState'] and sm.alive['carState']):
    return None
  gps = getattr(sm['carState'], 'vehicleGps', None)
  if gps is None or not gps.valid or not 0 <= now - gps.sampleMonoTime * 1e-9 < VEHICLE_AGE:
    return None
  if not (math.isfinite(gps.latitude) and math.isfinite(gps.longitude)) or abs(gps.latitude) > 85 or abs(gps.longitude) > 180:
    return None
  if not (gps.latitude or gps.longitude):
    return None
  course = math.radians(gps.headingDeg) if gps.headingValid and math.isfinite(gps.headingDeg) else None
  return gps.latitude, gps.longitude, course, int(gps.sampleMonoTime)


def fix_of_this_drive():
  """paramsd removes it when the drive starts and writes it with the first fix."""
  from openpilot.common.params import Params
  return bool(Params('/dev/shm/params').get('LastGPSPosition'))


class MapPose:
  """scene_pose.sample for the map of the cockpit, which would rather show a rough place than none and says so.

  remembered: where the car was parked, moved on by its own speed. direction False: the way it faces is not known yet."""
  def __init__(self, path=FILE, known=fix_of_this_drive, roads=None):
    self.path, self.known, self.roads = path, known, roads
    self.heading = scene_pose.Heading(roads)
    self.rough = False        # the kept place is only about where the car is
    self.remembered = False
    self.asked = False        # the kept place was used or refused in this drive
    self.car_seen = -math.inf

  def _remember(self, now, driven=False):
    # Somebody opens the cockpit in the middle of a drive: the car is no longer where it was parked
    if self.asked or driven and self.known():
      return
    self.asked = True
    place = read_place(self.path)
    if place is not None:
      self.rough = is_rough(self.path)
      self.heading = scene_pose.Heading(self.roads)
      self.heading.value, self.heading.place, self.heading.at = place[2], (*place[:2], now), now
      self.remembered = True

  def sample(self, sm, latest_gps_source, gps_course):
    now, source, heading = time.monotonic(), latest_gps_source(sm), self.heading
    car = sm.valid['carState'] and sm.alive['carState']
    if car:
      if now - self.car_seen > 5:
        self.asked = False     # another drive
      self.car_seen = now
    yaw_rate = float(sm['livePose'].angularVelocityDevice.z) if sm.valid['livePose'] and sm.alive['livePose'] else 0.0
    speed = max(0.0, float(sm['carState'].vEgo)) if car else 0.0
    if source is not None and 0 < sm[source].horizontalAccuracy <= scene_pose.MAX_ACCURACY:
      gps, course = sm[source], gps_course(sm[source])
      found = gps.latitude, gps.longitude, None if course is None else math.radians(course), sm.logMonoTime[source]
      accuracy = gps.horizontalAccuracy
      speed = speed if car else max(0.0, float(gps.speed))
    else:
      found, accuracy = vehicle_position(sm, now), VEHICLE_ACCURACY
    about = None
    if found is None and source is not None and scene_pose.MAX_ACCURACY < sm[source].horizontalAccuracy <= ROUGH:
      about = sm[source].latitude, sm[source].longitude, sm[source].horizontalAccuracy  # as the first ones after the start
    if found is None:
      if heading.place is None:
        self._remember(now, driven=car)
        heading = self.heading
      backwards = car and str(getattr(sm['carState'], 'gearShifter', '')) == 'reverse'
      way = -speed if backwards else speed
      place = heading.coast(now, way, yaw_rate)
      if about is not None and (place is None or self.remembered and scene_pose.distance(place, about[:2]) > SAME + 2 * about[2]):
        return scene_pose.pose_row(*about[:2], heading.value or 0.0, way, yaw_rate, sm.logMonoTime[source], now) | {'direction': False}
      if place is None:
        self.remembered = False
        return None
      row = scene_pose.pose_row(*place, heading.value, way, yaw_rate, int(now * 1e9), now) | {'estimated': True}
      if self.remembered:
        row |= {'remembered': True} | ({'direction': False} if self.rough else {})
      return row
    lat, lon, course, fix = found
    if heading.value is None:  # a position alone does not tell which way the car faces, the kept place near it does
      self._remember(now)
      heading = self.heading
    self.asked = True
    if self.remembered:
      self.remembered = False
      if not self.rough and heading.place is not None and scene_pose.distance((lat, lon), heading.place) < SAME + .1 * heading.blind:
        heading.position, heading.moved = (lat, lon), 0.0
      else:
        heading.value = heading.position = None
    value = heading.update(now, (lat, lon), course, speed, yaw_rate, fix)
    lat, lon = heading.improve(now, (lat, lon), accuracy, course, speed, yaw_rate, fix)
    row = scene_pose.pose_row(lat, lon, value or 0.0, speed, yaw_rate, fix, now)
    return row if value is not None else row | {'direction': False}


def snapshot(pose, now):
  row = scene_pose.snapshot(pose, now)
  return None if row is None else row | {key: pose[key] for key in ('remembered', 'direction') if key in pose}
