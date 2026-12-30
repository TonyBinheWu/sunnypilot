import pytest

from openpilot.common import egpu_diagnostics as diag
from openpilot.selfdrive.modeld import egpu_power_guard as guard, egpu_voltage_recovery as recovery
from openpilot.selfdrive.modeld.tests.test_egpu_power_wait import messages
from openpilot.selfdrive.modeld.tests.test_egpu_recovery import Clock


class Car:
  """Supply readings and Park, with a watch that is polled once a second instead of by its thread."""
  def __init__(self, tmp_path, reason='Panda voltage', limits=recovery.DEFAULT_LIMITS):
    self.limits = limits
    self.clock, self.panda, self.bridge, self.state = Clock(), 14300, 14100, {}
    self.trip, self.count, self.reason = tmp_path / 'trip', tmp_path / 'count.json', reason
    self.running, self.watches = True, 0
    self.trip.write_text(f'1234:{reason}')
    self.recovery = self.arm()

  def arm(self):
    return recovery.VoltageRecovery(self.clock, self.watch, self.trip, self.count, lambda: self.reason in diag.LOW_VOLTAGE)

  def watch(self):
    car = self

    class Watch(recovery.VoltageWatch):
      finished = property(lambda _: not car.running)

    self.watches += 1
    self.current = Watch(lambda: self.read('panda'), lambda: self.read('bridge'), self.clock, start=False, limits=self.limits)
    return self.current

  def read(self, name):
    value = getattr(self, name)
    if isinstance(value, Exception):
      raise value
    return value

  def drive(self, seconds, poll=True, **state):
    for _ in range(seconds):
      self.clock.now += 1
      if poll and not self.current.cancel.is_set():
        self.current.poll()
      if self.recovery.tick(messages(self.clock.now, **state)):
        return True
    return False


@pytest.fixture
def car(tmp_path):
  return Car(tmp_path)


def test_recovers_in_park_after_thirty_seconds(car):
  assert not car.drive(30) and not car.current.cancel.is_set()
  assert not car.drive(2) and car.current.cancel.is_set() and car.trip.exists()
  car.running = False  # the USB reader has ended
  assert car.drive(1) and not car.trip.exists() and recovery.recoveries(car.count) == 1


@pytest.mark.parametrize('name,value', [('panda', 12999), ('bridge', 12999), ('panda', 15501), ('bridge', None), ('panda', None),
                                        ('bridge', OSError('bus reset'))])
def test_one_bad_reading_starts_the_wait_again(car, name, value):
  car.running = False
  car.drive(25)
  good = getattr(car, name)
  setattr(car, name, value)
  car.drive(1)
  setattr(car, name, good)
  assert not car.drive(30) and car.drive(5)


def test_missing_readings_start_the_wait_again(car):
  car.running = False
  car.drive(25)
  car.drive(4, poll=False)
  assert not car.drive(30) and car.drive(5)


@pytest.mark.parametrize('state', [{'gear': 'drive'}, {'standstill': False}, {'enabled': True}, {'lat': True}])
def test_never_outside_park_or_with_assistance(car, state):
  car.running = False
  assert not car.drive(200, **state) and car.trip.exists()
  assert car.drive(3)


def test_leaving_park_while_the_reader_ends_waits_again(car):
  car.drive(32)
  assert car.current.cancel.is_set()
  car.running = False
  assert not car.drive(1, gear='drive') and car.trip.exists() and car.watches == 2
  assert not car.drive(30) and car.drive(5)


def test_another_trip_meanwhile_is_kept(car):
  car.running = False
  car.reason = 'SMU limit'
  assert not car.drive(100) and car.trip.exists()


def test_three_recoveries_per_boot(car):
  car.running = False
  for count in (1, 2, 3):
    car.trip.write_text('1234:Panda voltage')
    car.recovery = car.arm()
    assert car.drive(40) and recovery.recoveries(car.count) == count
  car.trip.write_text('1234:Panda voltage')
  car.recovery = car.arm()
  assert car.recovery.exhausted and not car.drive(100) and car.trip.exists()


@pytest.mark.parametrize('text', ['', '{}', '{"count": -1}', '{"count": true}', '[1]'])
def test_damaged_count_allows_no_more(tmp_path, text):
  path = tmp_path / 'count.json'
  assert recovery.recoveries(path) == 0
  path.write_text(text)
  assert recovery.recoveries(path) == recovery.LIMIT


def test_latch_stays_when_the_count_cannot_be_saved(car, monkeypatch):
  def full(*_):
    raise OSError('no space')
  monkeypatch.setattr(recovery, 'write_status', full)
  car.running = False
  assert not car.drive(100) and car.trip.exists()


@pytest.mark.parametrize('reason', diag.WATCHDOG_REASONS)
def test_only_low_voltage_can_recover(tmp_path, monkeypatch, reason):
  path = tmp_path / 'trip'
  path.write_text(f'1234:{reason}')
  monkeypatch.setattr(diag, 'WATCHDOG_TRIP', path)
  assert recovery.low_voltage_trip() == (reason in ('Panda voltage', 'bridge voltage'))


def test_high_voltage_is_told_apart_and_the_cutoff_is_unchanged():
  assert guard.MIN_MV == 11900
  for mv, tag in ((11899, 'bridge voltage'), (16001, 'high voltage')):
    with pytest.raises(guard.PowerFault) as fault:
      guard.bridge_power_uw(mv, 1000, False)
    assert guard._FAULT_TAGS[fault.value.reason] == tag
  assert guard.bridge_power_uw(11900, 1000, False)


def test_real_reader_thread_ends():
  watch = recovery.VoltageWatch(lambda: 14300, lambda: 14100)
  watch.cancel.set()
  watch.thread.join(5)
  assert watch.finished


def test_only_the_rav4_hybrid_has_other_limits():
  from types import SimpleNamespace
  assert recovery.car_limits(SimpleNamespace(carFingerprint='TOYOTA_RAV4_TSS2', flags=1305)) == recovery.RAV4_HYBRID
  for name, flags in (('TOYOTA_RAV4_TSS2', 1304), ('TOYOTA_COROLLA_TSS2', 1305), ('KIA_EV6', 1)):
    assert recovery.car_limits(SimpleNamespace(carFingerprint=name, flags=flags)) == recovery.Limits() == (13000, 13000, 0)


# Panda in mV once per second, from the drive in which a RAV4 hybrid lost its eGPU: charging, then not.
RAV4_CHARGING = (13145, 13156, 13112, 13090, 12936, 12969, 13013, 13068, 12969, 13101, 13002, 13134, 13123, 13112, 13167,
                 13002, 13112, 13079, 13002, 13035, 13035, 13134, 13123, 13090, 13068, 12980, 12914, 13035, 13068, 13101)
RAV4_FALLING = (12980, 12947, 12760, 12848, 12518, 12573, 12551, 12320, 12287, 12199, 12111, 11759, 11781, 11528, 11572, 11396)


def replay(car, values):
  for value in values:
    car.panda = car.bridge = value
    if car.drive(1):
      return True
  return False


def test_rav4_hybrid_recovers_with_its_normal_charging_voltage(tmp_path):
  (tmp_path / 'other').mkdir()
  car, other = Car(tmp_path, limits=recovery.RAV4_HYBRID), Car(tmp_path / 'other')
  car.running = other.running = False
  assert replay(car, RAV4_CHARGING * 2) and not replay(other, RAV4_CHARGING * 20)


def test_rav4_hybrid_stays_off_while_the_voltage_is_gone(tmp_path):
  car = Car(tmp_path, limits=recovery.RAV4_HYBRID)
  car.running = False
  assert not replay(car, RAV4_CHARGING[:15] + RAV4_FALLING + (11400,) * 200) and car.trip.exists()


@pytest.mark.parametrize('dip,seconds,kept', [(12300, 5, True), (12300, 6, False), (12299, 1, False), (None, 1, False)])
def test_rav4_hybrid_keeps_the_wait_only_through_a_short_dip(tmp_path, dip, seconds, kept):
  car = Car(tmp_path, limits=recovery.RAV4_HYBRID)
  car.running = False
  car.drive(20)
  car.bridge = dip
  car.drive(seconds)
  assert (car.current.stable_since is not None) == kept
  assert not car.current.ready


class Fault(Car):
  """An EV6: 12.6 to 12.9 V while it drives and stands."""
  def __init__(self, tmp_path, reason='sample gap'):
    self.states = []
    super().__init__(tmp_path, reason, recovery.Limits(12300, 12100, 5.))
    self.panda = self.bridge = 12700
    self.running = False

  def arm(self):
    return recovery.FaultRecovery('model', self.clock, self.watch, self.trip, self.count, lambda: self.reason, self.limits, self.states.append)


def test_a_late_watchdog_loads_the_model_again_in_park_at_the_voltage_of_an_ev6(tmp_path):
  car = Fault(tmp_path)
  assert not car.drive(100, gear='drive') and car.trip.exists() and car.states[-1]['reason'] == 'park'
  assert car.drive(5) and not car.trip.exists()
  car.recovery = car.arm()                       # a worker that failed without a latch
  assert car.drive(40) and recovery.recoveries(car.count) == 2


def test_faults_are_given_up_after_three_loads_and_not_at_a_low_voltage(tmp_path):
  car = Fault(tmp_path)
  car.bridge = 12000
  assert not car.drive(100)
  car.bridge = 12700
  for _ in range(3):
    car.recovery = car.arm()
    assert car.drive(40)
  car.recovery = car.arm()
  count = len(car.states)
  assert car.recovery.exhausted and not car.drive(100) and len(car.states) == count


@pytest.mark.parametrize('reason', diag.WATCHDOG_REASONS)
def test_no_electrical_or_thermal_trip_is_cleared(tmp_path, monkeypatch, reason):
  from openpilot.common import sunny_models
  path = tmp_path / 'trip'
  path.write_text(f'1234:{reason}')
  monkeypatch.setattr(diag, 'WATCHDOG_TRIP', path)
  monkeypatch.setattr(sunny_models, 'failure_info', lambda key: {'failure_reason': 'timeout'})
  electrical = reason in ('supply fault', 'input reserve', 'latched', 'Panda voltage', 'bridge voltage', 'high voltage', 'bridge current',
                          'bridge budget', 'SMU limit', 'PPT mismatch', 'guard fault')
  assert (recovery.recoverable_fault('model', path) is None) == electrical
  path.unlink()
  assert recovery.recoverable_fault('model', path) == 'timeout'


@pytest.mark.parametrize('code,again', [('usb_bridge', True), ('gpu_runtime', True), ('checksum', False), ('camera_pair', False),
                                        ('power_guard', False), ('unknown', False), (None, False)])
def test_only_errors_that_can_pass_are_tried_again(tmp_path, monkeypatch, code, again):
  from openpilot.common import sunny_models
  monkeypatch.setattr(sunny_models, 'failure_info', lambda key: {'failure_reason': code} if code else {})
  assert (recovery.recoverable_fault('model', tmp_path / 'none') == code and code is not None) == again


def test_the_wait_starts_above_the_cutoff_of_the_car():
  guard.min_mv.cache_clear()
  limits = recovery.fault_limits()
  assert limits.dip_mv > guard.min_mv() and limits.floor_mv < 12560  # the lowest an EV6 showed while driving
