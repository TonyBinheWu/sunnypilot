from math import degrees

import pytest

from openpilot.cereal import messaging
from opendbc.car.hyundai.spas import checksum, frame
from openpilot.selfdrive.ui import parking_sensors as ps
from openpilot.selfdrive.ui.parking_sensors import CanFeed, ParkingSensors, YawSensor


def event(t, text='00001b0030c00f', *, on=True, src=1, address=0x165, damaged=False):
  data = bytearray(frame(0x165, 7, None, 0).dat)
  data[3], data[5:12] = 0x49 if on else 0x48, bytes.fromhex(text)
  data[:2] = checksum(0x165, data).to_bytes(2, 'little')
  data[9] ^= damaged
  e = messaging.new_message('can', 1)
  e.logMonoTime = round(t * 1e9)
  e.can[0].address, e.can[0].src, e.can[0].dat = address, src, bytes(data)
  return e.to_bytes()


def reader(*events):
  queue = [list(events)]
  return ParkingSensors(1, lambda: queue.pop() if queue else [])


def test_the_newest_message_counts_and_gets_old():
  sensors = reader(event(10., '0010000020200c'), event(10.02), event(10.03, address=0x166))
  assert sensors.read(10.1) == [0, 0, 0, 0, 3, 3]
  assert sensors.read(10.3) == [0, 0, 0, 0, 3, 3]
  assert sensors.read(10.5) is None


def test_off_is_not_the_same_as_nothing_there():
  assert reader(event(10., '0000000000000c')).read(10.) == [0] * 6
  assert reader(event(10., '0000000000000c'), event(10.02, '0000000000000c', on=False)).read(10.1) is None


def test_only_the_cars_own_valid_message():
  for bad in (event(10., src=0), event(10., src=129), event(10., damaged=True)):
    assert reader(bad).read(10.) is None
  assert reader().read(10.) is None


def yaw_event(t, rate, *, src=1, damaged=False):
  data = bytearray(32)
  data[8:10] = round((rate + 163.84) / .005).to_bytes(2, 'little')
  data[:2] = checksum(0x4A, data).to_bytes(2, 'little')
  data[9] ^= damaged
  e = messaging.new_message('can', 1)
  e.logMonoTime = round(t * 1e9)
  e.can[0].address, e.can[0].src, e.can[0].dat = 0x4A, src, bytes(data)
  return e.to_bytes()


def drive(sensor, start, seconds, rate, standing, **kw):
  """5 rounds a second of 20 messages"""
  total = None
  for i in range(round(seconds * 5)):
    got = sensor.turned([yaw_event(start + i * .2 + k * .01, rate, **kw) for k in range(20)], standing)
    total = got if total is None else total + (got or 0.)
  return total


def test_the_yaw_rate_adds_up_after_its_zero_is_known():
  sensor = YawSensor(1)
  assert drive(sensor, 10., 1., 12., False) is None  # the car has not stood yet
  drive(sensor, 11., 1., .3, True)
  assert degrees(drive(sensor, 12., 4., -15.3 + .6, False)) == pytest.approx(-60 * ps.YAW_SCALE, abs=1.)
  assert abs(degrees(drive(sensor, 16., 1., .3, True))) < .4


def test_bad_late_and_foreign_yaw_messages_do_not_count():
  sensor = YawSensor(1)
  drive(sensor, 10., 1., 0., True)
  assert drive(sensor, 11., 1., 20., False, src=0) is None and drive(sensor, 11., 1., 20., False, damaged=True) is None
  assert sensor.turned([], False) is None
  assert sensor.turned([yaw_event(20., 20.)], False) is None  # a long gap is not filled


def test_one_feed_serves_both():
  feed = CanFeed(lambda: [event(10.)])
  sensors = ParkingSensors(1, lambda: feed.raws)
  assert sensors.read(10.) is None
  feed.read()
  assert sensors.read(10.) == [0, 0, 0, 0, 3, 3]
