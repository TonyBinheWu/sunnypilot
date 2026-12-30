"""Use the eGPU again after the vehicle voltage that stopped it has recovered.

The cutoff (11.9 V, Toyota 11.4 V, RAV4 hybrid 11 V) and its latch are unchanged. A low voltage is cleared
when Panda and the bridge both read a charging supply for 30 s, in Park with driving assistance
off. FaultRecovery does the same for a watchdog that was late and for a worker or USB link that failed. Current, power,
temperature and high voltage trips stay until the device restarts. A supply that keeps dropping gets three
tries per boot, so a weak battery is not loaded again and again. A car whose charging supply is
known to read lower gets its own Limits.

Panda and USB are read by a background thread, never by modeld's frame loop.
"""
from functools import partial
import json
from pathlib import Path
import threading
import time
from typing import NamedTuple

from openpilot.common.egpu_diagnostics import LOW_VOLTAGE, WATCHDOG_TRIP, watchdog_reason
from openpilot.common.egpu_recovery_status import write_status
from openpilot.common.swaglog import cloudlog
from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.selfdrive.modeld.egpu_power_wait import parked

RECOVERED_MV = 13000  # a resting 12 V battery stays below this, so the car is charging it
MAX_MV = 15500
STABLE_SECONDS = 30.
POLL_SECONDS = 1.
MAX_GAP = 3.          # longer without a reading starts the 30 s again
LIMIT = 3
STATUS_SECONDS = 1.
LOG_SECONDS = 15.
COUNT = Path('/dev/shm/carrot-egpu-voltage-recoveries.json')


FAULT_COUNT = Path('/dev/shm/carrot-egpu-fault-recoveries.json')
# The watchdog could not read or check the supply in time. It measured nothing wrong.
TIMING = frozenset(('bus busy', 'bus lock', 'bus unlock', 'USB status', 'deadline overrun', 'sample gap', 'late sample', 'late snapshot',
                    'pre-upload timeout', 'stale before upload', 'watchdog scheduling', 'latch watch', 'poll clock', 'upload clock',
                    'clock failure', 'stale bridge', 'late check'))
# Failures of the worker or the link that another load can cure. A wrong file, camera or power profile stays wrong.
TRANSIENT = frozenset(('usb_bridge', 'pcie', 'worker_busy', 'cadence', 'nonfinite', 'gpu_runtime', 'timeout', 'worker_connection'))


class Limits(NamedTuple):
  floor_mv: int = RECOVERED_MV
  dip_mv: int = RECOVERED_MV  # a short dip down to here does not start the 30 s again
  dip_seconds: float = 0.


DEFAULT_LIMITS = Limits()
# Its Panda reads 12.9 to 13.2 V while the car is charging, about 0.3 V under the supply because
# of the 0.6 ohm cable, so 30 s without a reading below 13.0 V never came.
RAV4_HYBRID = Limits(12700, 12300, 5.)


def car_limits(CP) -> Limits:
  from opendbc.car.toyota.values import CAR, ToyotaFlags
  if CP.carFingerprint == CAR.TOYOTA_RAV4_TSS2 and CP.flags & ToyotaFlags.HYBRID:
    return RAV4_HYBRID
  return DEFAULT_LIMITS


def low_voltage_trip():
  return watchdog_reason() in LOW_VOLTAGE


def recoverable_fault(key, trip=WATCHDOG_TRIP):
  """Why the selected model stopped, when another load may work. A latch counts before the error it causes on the next load."""
  if trip.exists():
    reason = watchdog_reason()
    return reason if reason in TIMING else None
  from openpilot.common import sunny_models
  reason = sunny_models.failure_info(key).get('failure_reason')
  return reason if reason in TRANSIENT else None


def fault_limits() -> Limits:
  """Above the cutoff of this car, not 13 V: an EV6 drives at 12.6 to 12.9 V. The voltage was not what stopped the eGPU."""
  from openpilot.selfdrive.modeld.egpu_power_guard import min_mv
  return Limits(min_mv() + 400, min_mv() + 200, 5.)


def recoveries(path=COUNT) -> int:
  try:
    value = json.loads(path.read_text())['count']
    return value if type(value) is int and 0 <= value <= LIMIT else LIMIT
  except FileNotFoundError:
    return 0
  except (OSError, ValueError, TypeError, KeyError):
    return LIMIT  # never reset a damaged count


def bridge_voltage():
  """mV at the eGPU, or None when it is missing, slow, faulty or cannot be read."""
  from openpilot.common.usbgpu_bus_lock import usbgpu_bus_lock
  from openpilot.system.hardware.usbgpu import usbgpu_power_snapshot
  with usbgpu_bus_lock():
    problem, sample = usbgpu_power_snapshot()
  return sample.get('voltage_mv') if problem is None else None


def panda_reader():
  from openpilot.cereal import messaging
  sm = messaging.SubMaster(['peripheralState'])

  def read():
    sm.update(0)
    key = 'peripheralState'
    if not sm.valid[key] or not 0 <= time.monotonic() - sm.recv_time[key] < 2. or str(sm[key].pandaType) == 'unknown':
      return None
    return sm[key].voltage
  return read


def within(mv, floor) -> bool:
  return mv is not None and floor <= mv <= MAX_MV


class VoltageWatch:
  def __init__(self, panda=None, bridge=bridge_voltage, clock=time.monotonic, wait=None, start=True, limits=DEFAULT_LIMITS):
    self.limits = limits
    self.panda_mv = self.bridge_mv = self.good_at = self.logged = None
    self.panda, self.bridge, self.clock = panda, bridge, clock
    self.cancel = threading.Event()
    self.wait = wait or self.cancel.wait
    self.stable_since = self.last = None
    self.thread = threading.Thread(target=self._work, name='egpu-voltage', daemon=True)
    if start:
      self.thread.start()

  def poll(self):
    try:
      # Panda first: while it is low the bridge is left alone.
      self.panda_mv = self.bridge_mv = None
      self.panda_mv = self.panda()
      if within(self.panda_mv, self.limits.dip_mv):
        self.bridge_mv = self.bridge()
    except Exception:
      pass
    now = self.clock()
    values = (self.panda_mv, self.bridge_mv)
    if self.last is not None and now - self.last > MAX_GAP:
      self.stable_since = None
    if all(within(mv, self.limits.floor_mv) for mv in values):
      self.good_at = now
      if self.stable_since is None:
        self.stable_since = now
    elif not all(within(mv, self.limits.dip_mv) for mv in values) or self.good_at is None or now - self.good_at > self.limits.dip_seconds:
      self.stable_since = None
    self.last = now

  def _work(self):
    from openpilot.selfdrive.modeld.egpu_recovery import background_scheduling
    try:
      background_scheduling()
    except OSError:
      pass
    if self.panda is None:
      self.panda = panda_reader()
    while not self.cancel.is_set():
      self.poll()
      if self.logged is None or self.last - self.logged >= LOG_SECONDS:
        self.logged = self.last
        cloudlog.warning(f"eGPU voltage wait: panda={self.panda_mv} mV, eGPU={self.bridge_mv} mV, needs {self.limits.floor_mv} mV")
      self.wait(POLL_SECONDS)

  @property
  def ready(self):
    since, last = self.stable_since, self.last
    return since is not None and self.clock() - last < MAX_GAP and last - since >= STABLE_SECONDS and self.good_at == last

  @property
  def finished(self):
    return not self.thread.is_alive()


class VoltageRecovery:
  def __init__(self, clock=time.monotonic, watch=None, trip=WATCHDOG_TRIP, count_path=COUNT, tripped=low_voltage_trip,
               limits=DEFAULT_LIMITS, name='voltage'):
    self.name = name
    watch = watch or partial(VoltageWatch, limits=limits)
    self.clock, self.watch_factory, self.trip, self.count_path, self.tripped = clock, watch, trip, count_path, tripped
    self.watch = None
    self.exhausted = recoveries(count_path) >= LIMIT
    if self.exhausted:
      log_event(f'{name}_wait_stopped', reason='too many recoveries in this boot', active_model='internal')
    else:
      self.watch = watch()
      log_event(f'{name}_wait', active_model='internal', requires=f'{limits.floor_mv / 1000:g} V for 30s, Park and assistance off')

  def tick(self, sm) -> bool:
    """True once the latch is gone. The caller then restarts modeld, which loads the eGPU as at any ignition."""
    if self.watch is None:
      return False
    if not self.watch.cancel.is_set():
      if self.watch.ready and parked(self.clock(), sm):
        self.watch.cancel.set()  # no USB reader may be left when the model worker starts
      return False
    if not self.watch.finished:
      return False
    if not self.watch.ready or not parked(self.clock(), sm):
      self.watch = self.watch_factory()  # the driver left Park meanwhile
      return False
    self.watch = None
    if not self.tripped():
      return False
    try:
      # Counted before the latch is removed, so a crash cannot give extra tries.
      write_status({'count': recoveries(self.count_path) + 1}, self.count_path)
      self.trip.unlink(missing_ok=True)
    except OSError as exc:
      log_event(f'{self.name}_wait_stopped', reason=type(exc).__name__, active_model='internal')
      return False
    log_event(f'{self.name}_recovered', result='restarting modeld in Park')
    return True


class FaultRecovery(VoltageRecovery):
  """Loads the model again in Park after a late watchdog, a lost USB link or a failed worker, up to three times per boot."""
  def __init__(self, key, clock=time.monotonic, watch=None, trip=WATCHDOG_TRIP, count_path=FAULT_COUNT, fault=None, limits=None, status=write_status):
    fault = fault or partial(recoverable_fault, key)
    super().__init__(clock, watch, trip, count_path, lambda: fault() is not None, limits or fault_limits(), 'fault')
    self.status, self.next_status = status, 0.
    cloudlog.warning(f"eGPU stopped: {fault()}, attempt {recoveries(count_path) + 1} of {LIMIT}, {'given up' if self.exhausted else 'loads again in Park'}")

  def tick(self, sm) -> bool:
    loading = super().tick(sm)
    if self.watch is not None and self.clock() >= self.next_status:
      self.next_status = self.clock() + STATUS_SECONDS
      try:
        self.status({'state': 'waiting', 'reason': 'park', 'attempts': recoveries(self.count_path), 'limit': LIMIT, 'updated': self.clock()})
      except OSError:
        pass
    return loading
