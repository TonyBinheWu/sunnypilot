from types import SimpleNamespace as NS
import os
import tempfile

import numpy as np
import pytest

from openpilot.selfdrive.modeld import compute_coordinator as coord, egpu_power_guard as guard
from openpilot.selfdrive.modeld.egpu_output_slot import CAPACITY, HEADER, OutputSlot, describe


def test_owner_timing_respects_existing_watch_and_clears_idle_history(monkeypatch, tmp_path):
  import json
  from openpilot.selfdrive.modeld import gpu_workload as work
  monkeypatch.setattr(work, 'ROOT', tmp_path)
  monkeypatch.setattr(work, 'WATCH', tmp_path/'watch')
  task = work.GpuWorkload(NS(arch='gfx1200'), 'fixture')
  task.start = 0.
  task.completed(.1, 1.)
  assert not task.path.exists()
  task.guard = NS(last=dict(bridge_mv=12800, ppt_w=74, hotspot_c=54, diagnostic='private'), tripped=False)
  work.WATCH.touch()
  now = work.WATCH.stat().st_mtime
  monkeypatch.setattr(work, 'time', NS(time=lambda: now+1))
  for i in range(20):
    end = 1+(i+1)/20
    task.completed(end-(.06 if i == 19 else .04), end)
  row = json.loads(task.path.read_text())
  assert row['bridge_mv'] == 12800 and row['ppt_w'] == 74 and row['hotspot_c'] == 54 and 'diagnostic' not in row
  task.guard.tripped = True
  task.completed(2.96, 3.)
  assert 'bridge_mv' not in json.loads(task.path.read_text())
  assert row['worker_samples'] == 20 and row['worker_over_50ms'] == 1
  assert row['worker_p50_ms'] == row['worker_p95_ms'] == 40 and row['worker_max_ms'] == 60


@pytest.fixture
def slots():
  source = dict(plan=np.arange(990, dtype=np.float32).reshape(1,33,30)[:, :, ::2],
                action=np.array([[.1,.25]], dtype=np.float16), legacy=True, curvature=np.float32(.3))
  spec = describe(source)
  with tempfile.TemporaryFile() as f:
    f.truncate(CAPACITY)
    tx = OutputSlot(f.fileno(), spec, writer=True)
    rx = OutputSlot(f.fileno(), spec, writer=False)
    yield source, tx, rx
    rx.close()
    tx.close()


def test_slot_preserves_types_and_consumer_lifetime(slots):
  source, tx, rx = slots
  first = rx.receive(tx.send(source))
  for k,v in first.items():
    assert type(v) is type(source[k])
    np.testing.assert_array_equal(v, source[k])
  source['plan'].fill(0)
  second = rx.receive(tx.send(source))
  assert first['plan'].sum() > 0 and second['plan'].sum() == 0
  assert first['plan'].flags.writeable


@pytest.mark.parametrize('bad', [True, None, -1, 0, 2, 1.0, '1'])
def test_slot_rejects_wrong_identity(slots, bad):
  source, tx, rx = slots
  seq = tx.send(source)
  with pytest.raises(RuntimeError):
    rx.receive(bad)
  rx.receive(seq)
  with pytest.raises(RuntimeError):
    rx.receive(seq)


def test_slot_torn_write_and_schema_drift(slots):
  source, tx, rx = slots
  tx.send(source)
  HEADER.pack_into(tx.memory, 0, 1)
  with pytest.raises(RuntimeError):
    rx.receive(1)
  for v in (source['plan'].astype(np.float64), np.zeros(1), False):
    with pytest.raises(ValueError):
      tx.send(dict(source, plan=v))


@pytest.mark.parametrize('shape', [(True,), (99, 1024), (-1,), (0,), [10], (1,)*7])
def test_worker_cannot_exceed_layout(shape):
  with tempfile.TemporaryFile() as f:
    f.truncate(CAPACITY)
    with pytest.raises(ValueError):
      OutputSlot(f.fileno(), (('plan', '<f4', shape, 'array'),), writer=False)
  assert describe({'plan':np.zeros(CAPACITY)}) is None
  assert describe({'x':np.array([None])}) is None


def test_backpressure_on_slow_dropped_stale_or_replaced_primary():
  a = coord.SceneAdmission()
  m = NS(modelExecutionTime=.042, frameDropPerc=0., visionCompute='usbGpu', actionModelId='a', actionModelSource='usbGpu')
  assert not a.update(1, 1, m)
  assert a.update(2.01, 2., m)
  for field, bad in [('modelExecutionTime', .048), ('frameDropPerc', 1.), ('modelExecutionTime', float('nan'))]:
    prev = getattr(m, field)
    setattr(m, field, bad)
    assert not a.update(3, 3, m)
    setattr(m, field, prev)
    assert not a.update(3.4, 3.4, m)
    assert a.update(4.1, 4.1, m)
  m.actionModelId = 'next'
  assert not a.update(4.2, 4.2, m)
  assert not a.update(6., 5.5, m)
  assert not a.update(6., 6., None)


@pytest.mark.parametrize('backend', coord.BACKENDS)
@pytest.mark.skipif(not os.sys.platform.startswith('linux'), reason='AGNOS flock')
def test_gpu_lease_excludes_all_other_workers(backend, tmp_path, monkeypatch):
  monkeypatch.setattr(coord, 'OWNER', tmp_path/'owner')
  monkeypatch.setattr(coord, 'POWER_TRIP', tmp_path/'trip')
  first, second = coord.GpuOwner(), coord.GpuOwner()
  first.acquire(backend)
  for other in coord.BACKENDS:
    with pytest.raises(RuntimeError, match='previous eGPU'):
      second.acquire(other)
  first.file.close()
  coord.POWER_TRIP.touch()
  with pytest.raises(RuntimeError, match='latched'):
    second.acquire(backend)


@pytest.mark.parametrize('cause,tag', [('late voltage sample (8.0 ms)', 'late sample'), ('low Panda supply voltage', 'Panda voltage'),
                                      ('SMU power or thermal trip', 'SMU limit'), ('private data', 'guard fault')])
def test_fault_is_bounded_and_first_writer_wins(cause, tag, tmp_path, monkeypatch):
  from openpilot.common.egpu_diagnostics import WATCHDOG_REASONS
  marker = tmp_path/'trip'
  monkeypatch.setattr(guard, 'TRIP', marker)
  guard.latch_trip(guard.PowerFault(cause))
  guard.latch_trip(guard.PowerFault('supply fault'))
  assert marker.read_text() == f'{os.getpid()}:{tag}' and tag in WATCHDOG_REASONS
