import json
import math
from types import SimpleNamespace as NS

import pytest

from openpilot.selfdrive.navigation import last_place, scene_pose
from openpilot.selfdrive.navigation.last_place import MapPose, PlaceKeeper, is_rough, read_place, snapshot

HOME = (25.04, 121.56, 1.2)


def north(metres):
  return HOME[0] + metres / scene_pose.DEGREE, HOME[1]


class Drive(dict):
  """One drive as the web server sees it: ten looks a second, each part can be missing."""
  def __init__(self, monkeypatch, path, known=False):
    self.clock = 100.
    monkeypatch.setattr(last_place, 'time', NS(monotonic=lambda: self.clock))
    self.car = NS(vEgo=0., gearShifter='park', vehicleGps=NS(valid=False))
    super().__init__(gpsLocation=NS(latitude=0., longitude=0., horizontalAccuracy=3., speed=0.), carState=self.car,
                     livePose=NS(angularVelocityDevice=NS(z=0.)))
    self.valid = self.alive = {'carState': True, 'livePose': True}
    self.logMonoTime = {'gpsLocation': 0}
    self.source = self.course = None
    self.fix = known
    self.map = MapPose(path, lambda: self.fix)

  def run(self, seconds=.1):
    for _ in range(max(1, round(seconds * 10))):
      self.clock += .1
      self.logMonoTime['gpsLocation'] = int(self.clock * 1e9)
      row = snapshot(self.map.sample(self, lambda _: self.source, lambda _: self.course), self.clock + .01)
    return row

  def gps(self, place):
    self.source = 'gpsLocation'
    self['gpsLocation'].latitude, self['gpsLocation'].longitude = place


@pytest.fixture
def parked(tmp_path):
  path = tmp_path / 'state/last_place.json'
  path.parent.mkdir()
  path.write_text(json.dumps(dict(zip(('lat', 'lon', 'heading'), HOME, strict=True))))
  return path


def test_the_map_is_there_at_once_where_the_car_was_parked(monkeypatch, parked):
  drive = Drive(monkeypatch, parked)
  row = drive.run()
  assert row['remembered'] and row['estimated'] and (row['lat'], row['lon'], row['heading']) == HOME
  assert drive.run(600)['remembered']                                   # a garage without reception
  drive.car.vEgo, drive.car.gearShifter = 2., 'drive'
  row = drive.run(10)
  assert scene_pose.distance((row['lat'], row['lon']), HOME) == pytest.approx(20, abs=.5)
  drive.gps((row['lat'], row['lon']))                                   # the first position is slow, without a course
  row = drive.run()
  assert 'remembered' not in row and 'direction' not in row and not row['estimated'] and row['heading'] == pytest.approx(HOME[2])


def test_backing_out_of_a_space_moves_the_map_backwards(monkeypatch, parked):
  drive = Drive(monkeypatch, parked)
  drive.run()
  drive.car.vEgo, drive.car.gearShifter = 1., 'reverse'
  row = drive.run(10)
  assert (row['lat'] - HOME[0]) * scene_pose.DEGREE == pytest.approx(-10 * math.cos(HOME[2]), abs=.2) and row['speed'] == -1


def test_a_car_that_was_moved_does_not_keep_the_old_direction(monkeypatch, parked):
  drive = Drive(monkeypatch, parked)
  drive.run()
  drive.gps(north(500))
  row = drive.run()
  assert row['direction'] is False and row['lat'] == pytest.approx(north(500)[0], abs=1e-6) and 'remembered' not in row
  drive.car.vEgo, drive.course = 8., 90.
  row = drive.run()
  assert 'direction' not in row and row['heading'] == pytest.approx(math.pi / 2, abs=1e-3)


def test_a_position_shows_the_map_before_the_car_moves(monkeypatch, tmp_path, parked):
  drive = Drive(monkeypatch, tmp_path / 'none')
  assert drive.run(5) is None
  drive.gps(HOME[:2])
  assert drive.run(60)['direction'] is False
  drive = Drive(monkeypatch, parked)
  drive.gps(north(8))
  row = drive.run(60)
  assert 'direction' not in row and row['heading'] == pytest.approx(HOME[2])


def test_the_receiver_of_the_car_is_used_until_ours_is_ready(monkeypatch, tmp_path):
  drive = Drive(monkeypatch, tmp_path / 'none')
  drive.car.vehicleGps = NS(valid=True, latitude=HOME[0], longitude=HOME[1], headingDeg=45., headingValid=False, sampleMonoTime=int(drive.clock * 1e9))
  assert drive.run()['direction'] is False
  drive.car.vehicleGps.headingValid, drive.car.vEgo = True, 5.
  assert drive.run()['heading'] == pytest.approx(math.pi / 4, abs=1e-3)
  drive.gps(north(3))
  assert drive.run()['lat'] == pytest.approx(north(3)[0], abs=2e-5)  # eased over from the other receiver
  for change in ({'valid': False}, {'sampleMonoTime': 1}, {'latitude': math.nan}, {'latitude': 0., 'longitude': 0.}):
    drive = Drive(monkeypatch, tmp_path / 'none')
    good = {'valid': True, 'latitude': HOME[0], 'longitude': HOME[1], 'headingDeg': 45., 'headingValid': True, 'sampleMonoTime': int(100e9)}
    drive.car.vehicleGps = NS(**good)
    assert drive.run() is not None
    drive = Drive(monkeypatch, tmp_path / 'none')
    drive.car.vehicleGps = NS(**good | change)
    assert drive.run() is None


def test_the_parked_place_is_not_shown_in_the_middle_of_a_drive(monkeypatch, parked):
  drive = Drive(monkeypatch, parked, known=True)
  assert drive.run(5) is None
  drive.fix = False                                                     # the next drive has begun
  assert drive.run()['remembered']


def test_after_too_long_without_a_position_the_place_is_not_taken_again(monkeypatch, parked):
  drive = Drive(monkeypatch, parked)
  drive.car.vEgo, drive.car.gearShifter = 20., 'drive'
  assert drive.run(60)['remembered'] and drive.run(60) is None


def test_the_device_scene_and_the_curve_speed_never_see_the_parked_place():
  assert scene_pose.snapshot(None, 1.) is None
  row = scene_pose.pose_row(*HOME, 0., 0., int(1e9), 1.)
  assert set(scene_pose.snapshot(row, 1.)) == {'lat', 'lon', 'heading', 'speed', 'yawRate', 'age', 'estimated'}


def test_the_place_is_kept_when_parked_and_rough_when_nobody_knows(tmp_path):
  path = tmp_path / 'state/last_place.json'
  keeper, now = PlaceKeeper(path), [0.]
  pose = dict(zip(('lat', 'lon', 'heading'), HOME, strict=True))

  def run(seconds, row, speed, park=False):
    for _ in range(round(seconds * 10)):
      now[0] += .1
      keeper.update(now[0], row, speed, park)

  run(5, pose, 0.)                                                      # a short stop
  assert read_place(path) is None
  run(2, pose, 0., park=True)
  assert read_place(path) == HOME
  before = path.stat().st_mtime_ns
  run(600, {**pose, 'lat': north(1)[0]}, 0., park=True)
  assert path.stat().st_mtime_ns == before                              # not written again for a metre
  run(20, None, 10.)
  assert read_place(path) == HOME
  run(20, None, 10.)
  assert read_place(path) == HOME and is_rough(path)                    # still better than no map
  run(2, pose, 0., park=True)
  assert read_place(path) == HOME and not is_rough(path)


def test_a_place_is_kept_on_the_way_but_seldom(tmp_path):
  path = tmp_path / 'state/last_place.json'
  keeper, written = PlaceKeeper(path), 0
  for i in range(6000):  # ten minutes with 20 m/s
    place = north(2. * i)
    before = path.stat().st_mtime_ns if path.exists() else 0
    keeper.update(i * .1, {'lat': place[0], 'lon': place[1], 'heading': 0.}, 20., False)
    written += before != (path.stat().st_mtime_ns if path.exists() else 0)
  assert 9 <= written <= 11 and scene_pose.distance(read_place(path)[:2], north(12000.)) < 1300


def test_a_rough_place_has_no_direction(monkeypatch, parked):
  parked.write_text(json.dumps({**json.loads(parked.read_text()), 'rough': True}))
  drive = Drive(monkeypatch, parked)
  row = drive.run()
  assert row['remembered'] and row['direction'] is False
  drive.gps(north(8))
  assert drive.run()['direction'] is False  # the direction of a place that is only about right is not taken


def test_the_first_bad_positions_already_show_the_map(monkeypatch, tmp_path, parked):
  drive = Drive(monkeypatch, tmp_path / 'none')
  drive.gps(HOME[:2])
  drive['gpsLocation'].horizontalAccuracy = 60.
  row = drive.run()
  assert row['direction'] is False and row['lat'] == pytest.approx(HOME[0])
  drive['gpsLocation'].horizontalAccuracy = 400.
  assert Drive(monkeypatch, tmp_path / 'none').run() is None
  drive = Drive(monkeypatch, parked)  # it stands where it was parked, the bad position only agrees
  drive.gps(north(30))
  drive['gpsLocation'].horizontalAccuracy = 60.
  assert drive.run()['lat'] == HOME[0]
  drive.gps(north(5000))              # it was moved
  assert drive.run()['lat'] == pytest.approx(north(5000)[0], abs=1e-6)


@pytest.mark.parametrize('text', ['', '[]', '{"lat": 1}', '{"lat": NaN, "lon": 1, "heading": 0}', '{"lat": 0, "lon": 0, "heading": 0}'])
def test_a_damaged_file_is_no_place(tmp_path, text):
  (tmp_path / 'p').write_text(text)
  assert read_place(tmp_path / 'p') is None
