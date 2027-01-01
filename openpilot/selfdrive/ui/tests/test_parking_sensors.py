from openpilot.cereal import messaging
from opendbc.car.hyundai.spas import checksum, frame
from openpilot.selfdrive.ui.parking_sensors import ParkingSensors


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
