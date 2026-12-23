"""Wait for the eGPU's switched supply while the internal model keeps driving.

A remotely started car (Remote Smart Parking Assist) reports ignition but can leave the
accessory supply off. The bridge is then absent, or enumerated without 12V. That is not a
fault: the model must not be loaded, or its artifact blamed, until the supply is stable.
USB is read by a background thread only, never by modeld's frame loop.
"""
import threading
import time

from openpilot.common.egpu_recovery_status import STATUS, write_status
from openpilot.selfdrive.modeld.egpu_events import log_event

STABLE_SECONDS = 5.   # long enough to bridge the voltage drop of a following start
POLL_SECONDS = 1.
NOTICE_SECONDS = 120.  # a bridge that never appears was probably unplugged


def supply_state() -> str:
  """'absent', 'off' or 'on'. Without a voltage reading the loader decides, as before."""
  from openpilot.common.usbgpu_bus_lock import usbgpu_bus_lock
  from openpilot.selfdrive.modeld.helpers import usbgpu_present
  from openpilot.system.hardware.usbgpu import USBGPU_MIN_POWER_MV, usbgpu_power_snapshot
  if not usbgpu_present():
    return 'absent'
  try:
    with usbgpu_bus_lock():
      _, sample = usbgpu_power_snapshot()
  except OSError:
    return 'on'
  voltage = sample.get('voltage_mv')
  return 'off' if voltage is not None and voltage < USBGPU_MIN_POWER_MV else 'on'


def wait_for_supply(timeout, poll=.25, state=supply_state, clock=time.monotonic, sleep=time.sleep) -> str:
  deadline = clock() + timeout
  while (value := state()) != 'on' and clock() < deadline:
    sleep(poll)
  return value


def load_can_wait(error, path, state=supply_state) -> bool:
  """A failed first load is no fault while the supply is missing or the link is still coming up."""
  if error is None:
    return False
  if state() != 'on':
    return True
  from openpilot.selfdrive.modeld.egpu_recovery import background_capable, retryable_preparation
  return background_capable(path) and retryable_preparation(error, {})


class SupplyWatch:
  def __init__(self, state=supply_state, clock=time.monotonic, wait=None):
    self.read, self.clock = state, clock
    self.cancel = threading.Event()
    self.wait = wait or self.cancel.wait
    self.started_at = clock()
    self.stable_since = None
    self.state = 'absent'
    self.stable = False
    self.thread = threading.Thread(target=self._work, name='egpu-supply', daemon=True)
    self.thread.start()

  def poll(self):
    try:
      self.state = self.read()
    except Exception:
      self.state = 'absent'
    now = self.clock()
    if self.state != 'on':
      self.stable_since = None
    elif self.stable_since is None:
      self.stable_since = now
    return self.stable_since is not None and now - self.stable_since >= STABLE_SECONDS

  def _work(self):
    from openpilot.selfdrive.modeld.egpu_recovery import background_scheduling
    try:
      background_scheduling()
    except OSError:
      pass
    while not self.cancel.is_set():
      if self.poll():
        self.stable = True
        return
      self.wait(POLL_SECONDS)

  @property
  def ready(self):
    # The thread has ended, so nothing else touches USB when the model worker starts.
    return self.stable and not self.thread.is_alive()

  @property
  def visible(self):
    return self.state != 'absent' or self.clock() - self.started_at < NOTICE_SECONDS


def parked(now, sm) -> bool:
  if not all(sm.valid[k] and sm.alive[k] and 0 <= now - sm.recv_time[k] < .25 for k in ('carState', 'selfdriveState', 'carControl')):
    return False
  cs = sm['carState']
  return (cs.standstill and abs(cs.vEgo) < .01 and str(cs.gearShifter) == 'park' and not sm['selfdriveState'].enabled and
          not sm['carControl'].latActive and not sm['carControl'].longActive)


class ParkedReload:
  """For models that cannot be prepared beside the internal one: load them by restarting modeld in Park."""
  def __init__(self, clock=time.monotonic, watch=SupplyWatch, status_path=STATUS):
    self.clock, self.status_path = clock, status_path
    self.watch = watch()
    self.next_status = 0.
    log_event('supply_wait', active_model='internal', then='modeld restart in Park')

  def tick(self, sm) -> bool:
    now = self.clock()
    if self.watch.ready and parked(now, sm):
      log_event('supply_ready', result='restarting modeld in Park')
      return True
    if self.watch.visible and now >= self.next_status:
      write_status({'state': 'ready' if self.watch.ready else 'waiting', 'reason': 'park' if self.watch.ready else 'power',
                    'attempts': 0, 'limit': 0, 'updated': now}, self.status_path)
      self.next_status = now + 1
    return False
