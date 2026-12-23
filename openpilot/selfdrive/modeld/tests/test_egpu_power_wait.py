import json
import threading
from types import SimpleNamespace as NS

import pytest

from openpilot.common.egpu_recovery_status import read_status, recovery_badge
from openpilot.selfdrive.modeld import egpu_power_wait as power, egpu_recovery as recovery
from openpilot.selfdrive.modeld.jetlink.model import JoiningModel
from openpilot.selfdrive.modeld.tests.test_egpu_recovery import Clock, Messages, Task


class Watch:
  """The supply watcher without its thread."""
  def __init__(self):
    self.cancel = threading.Event()
    self.ready, self.visible = False, True


@pytest.fixture
def manager(tmp_path):
  (tmp_path / 'installed.json').write_text(json.dumps({'format': 'comma-generic-onnx'}))
  clock = Clock()
  value = recovery.EgpuRecovery(tmp_path / 'model.pkl', 1344, 760, clock=clock, task_factory=Task, watch_factory=Watch,
                                status_path=tmp_path / 'status.json', budget_path=tmp_path / 'budget.json')
  return value, clock


def advance(manager, seconds, *, present=True, work=.02):
  value, clock = manager
  for _ in range(round(seconds / .05)):
    clock.now += .05
    value.observe(True, work, 0)
    value.tick(Messages(clock.now), present)


def test_unpowered_egpu_waits_without_an_attempt_or_an_error(manager):
  value, clock = manager
  value.await_supply()
  advance(manager, 1800, present=False)
  assert value.task is None and value.attempts == 0
  assert recovery_badge(read_status(value.status_path, clock.now)) == ('eGPU WAIT', 'loading')


def test_powered_egpu_is_prepared_and_taken_over_when_stopped(manager):
  value, clock = manager
  value.await_supply()
  advance(manager, 60)
  assert value.task is None
  value.watch.ready = True
  advance(manager, 4)
  task = value.task
  assert task is not None and value.watch is None and value.attempts == 1
  task.ready_at = clock.now
  assert value.tick(Messages(clock.now, moving=True), True) is None
  assert value.tick(Messages(clock.now, moving=False), True) is task.model
  assert value.state == 'idle' and not value.supply_wait


@pytest.mark.parametrize('interruption', ['usb', 'late', 'link'])
def test_supply_drop_while_loading_waits_for_power_again(manager, interruption):
  value, clock = manager
  value.await_supply()
  value.watch.ready = True
  advance(manager, 4)
  task = value.task
  if interruption == 'link':
    task.error = RuntimeError('PCIe link not up (LTSSM=0x00)')
  else:
    advance(manager, .1, present=interruption != 'usb', work=.2 if interruption == 'late' else .02)
    assert task.cancel.is_set()
    task.error = InterruptedError('eGPU recovery cancelled')
  task.done.set()
  advance(manager, .1)
  assert value.state == 'waiting' and value.watch is not None and not value.exhausted
  advance(manager, 100)
  assert value.task is None  # the new watcher has not seen stable power
  value.watch.ready = True
  advance(manager, 4)
  assert value.task is not None and value.attempts == 2


def test_real_failures_still_end_in_an_error(manager):
  value, _ = manager
  value.await_supply()
  for _ in range(3):
    value.watch.ready = True
    advance(manager, 64)
    value.task.error = RuntimeError('PCIe link not up (LTSSM=0x00)')
    value.task.done.set()
    advance(manager, .1)
  assert value.state == 'stopped' and value.reason == 'attempts_exhausted'


def test_bad_artifact_is_not_retried(manager):
  value, _ = manager
  value.await_supply()
  value.watch.ready = True
  advance(manager, 4)
  value.task.error = ValueError('eGPU recovery artifact changed or rejected')
  value.task.done.set()
  advance(manager, .1)
  assert value.state == 'stopped'


def test_no_chance_to_switch_does_not_use_up_the_attempts(manager):
  value, _ = manager
  value.await_supply()
  for _ in range(6):
    value.watch.ready = True
    advance(manager, 64)
    value.task.error = recovery.ReadyExpired('eGPU ready wait expired')
    value.task.done.set()
    advance(manager, .1)
    assert value.state == 'waiting' and value.attempts == 0


def test_a_new_drive_is_not_blocked_by_earlier_attempts(manager):
  value, _ = manager
  value.attempts, value.exhausted = 3, True
  value.await_supply()
  assert value.attempts == 0 and not value.exhausted
  assert json.loads(value.budget_path.read_text()) == {'attempts': 0, 'stopped': False}


def test_supply_must_stay_on():
  clock, states = Clock(), iter(['absent', 'off', 'on', 'on', 'on', 'off', *['on'] * 6])
  watch = power.SupplyWatch.__new__(power.SupplyWatch)
  watch.read, watch.clock, watch.stable_since, watch.state = lambda: next(states), clock, None, 'absent'
  results = []
  for _ in range(12):
    results.append(watch.poll())
    clock.now += 1
  assert results == [False] * 11 + [True]


def test_watcher_thread_ends_before_it_reports_ready():
  clock = Clock()
  def wait(seconds):
    clock.now += seconds
  watch = power.SupplyWatch(lambda: 'on', clock, wait)
  watch.thread.join(5)
  assert watch.ready
  def broken():
    raise OSError('bus reset')
  watch = power.SupplyWatch(broken, clock, lambda _: watch_cancel(watch))
  watch.cancel.set()
  watch.thread.join(5)
  assert not watch.ready


def watch_cancel(watch):
  watch.cancel.set()


def test_start_waits_only_briefly_for_the_supply():
  clock = Clock()
  def sleep(seconds):
    clock.now += seconds
  assert power.wait_for_supply(5, state=lambda: 'on' if clock.now > 102 else 'off', clock=clock, sleep=sleep) == 'on'
  assert clock.now < 103
  assert power.wait_for_supply(5, state=lambda: 'off', clock=clock, sleep=sleep) == 'off'


def test_failed_first_load(tmp_path):
  path = tmp_path / 'model.pkl'
  link, bad = RuntimeError('PCIe link not up (LTSSM=0x00)'), ValueError('bad artifact')
  assert power.load_can_wait(bad, None, lambda: 'off')
  assert not power.load_can_wait(link, path, lambda: 'on')
  (tmp_path / 'installed.json').write_text(json.dumps({'format': 'comma-generic-onnx'}))
  assert power.load_can_wait(link, path, lambda: 'on')
  assert not power.load_can_wait(bad, path, lambda: 'on')
  assert not power.load_can_wait(None, path, lambda: 'off')


def messages(now, gear='park', standstill=True, enabled=False, lat=False):
  value = Messages(now)
  value['carState'] = NS(standstill=standstill, vEgo=0., gearShifter=gear)
  value['selfdriveState'] = NS(enabled=enabled)
  value['carControl'] = NS(latActive=lat, longActive=False)
  return value


def test_other_models_reload_only_in_park(tmp_path):
  clock = Clock()
  reload = power.ParkedReload(clock, Watch, tmp_path / 'status.json')
  assert not reload.tick(messages(clock.now))
  assert read_status(tmp_path / 'status.json', clock.now)['reason'] == 'power'
  reload.watch.ready = True
  for case in ({'gear': 'drive'}, {'standstill': False}, {'enabled': True}, {'lat': True}):
    assert not reload.tick(messages(clock.now, **case))
  stale = messages(clock.now)
  stale.recv_time['carState'] -= 1
  assert not reload.tick(stale)
  assert reload.tick(messages(clock.now))


def test_an_idle_jetlink_wrapper_can_be_replaced():
  model = JoiningModel.__new__(JoiningModel)
  closed = []
  model.active, model.client, model.preparation = False, None, None
  model.connection = NS(close=lambda: closed.append(True))
  assert model.idle
  model.close()
  assert closed == [True] and model.connection is None
