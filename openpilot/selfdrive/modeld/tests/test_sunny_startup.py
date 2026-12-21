import mmap
from multiprocessing.connection import Connection
import os
import queue
import socket
import struct
import threading
import time
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.modeld import sunny_runner as runner


@pytest.fixture
def pair():
  parent, child = socket.socketpair()
  model = object.__new__(runner.SunnyModelState)
  model.connection, peer = Connection(parent.detach()), Connection(child.detach())
  model.responses = queue.SimpleQueue()
  reader = threading.Thread(target=runner.read_responses, args=(model.connection, model.responses), daemon=True)
  reader.start()
  model.process = None
  model.shared = mmap.mmap(-1, 8)
  model.dims, model.stride, model.uv_offset, model.size = (2, 1), 2, 2, 4
  model.key, model.startup_grace_available, model.drain_deadline = 'test-big', True, None

  def frame(number, prepare=False):
    buf = SimpleNamespace(data=bytes([number]) * 4, width=2, height=1, stride=2, uv_offset=2)
    return model.run(dict.fromkeys(model.vision_input_names, buf), {}, {}, prepare)

  try:
    yield model, peer, frame
  finally:
    model.close()
    peer.close()
    reader.join(2)
    assert not reader.is_alive()


def test_slot_sequence_survives_prepare_and_reset_and_rejects_duplicate(pair):
  import tempfile
  import numpy as np
  from openpilot.selfdrive.modeld.egpu_output_slot import CAPACITY, OutputSlot, describe
  model, peer, frame = pair
  source = {'action': np.array([[.1, .25]], dtype=np.float32)}
  with tempfile.TemporaryFile() as f:
    f.truncate(CAPACITY)
    tx = OutputSlot(f.fileno(), describe(source), writer=True)
    model.output_slot = OutputSlot(f.fileno(), describe(source), writer=False)
    peer.send((True, tx.send(source)))
    assert frame(1, prepare=True) is None
    assert peer.recv() == ({}, {})
    peer.send((True, None))
    model.reset()
    assert peer.recv() == 'reset'
    peer.send((True, tx.send(source)))
    np.testing.assert_array_equal(frame(2)['action'], source['action'])
    assert peer.recv() == ({}, {})
    peer.send((True, 2))
    with pytest.raises(RuntimeError, match='sequence'):
      frame(3)
    assert model.output_slot is None and model.shared is None
    tx.close()


def test_two_plane_copy_preserves_slot_spacing(pair):
  model, peer, _ = pair
  model._accept_layout({'views': ['nav_map'], 'plane_bytes': 3}, 3)
  assert model.views == {'nav_map': None}
  for i in range(2):
    src = {key: SimpleNamespace(data=bytes([10*i+j])*4, width=2, height=1, stride=2, uv_offset=2)
           for j, key in enumerate(model.vision_input_names, 1)}
    peer.send((True, 'ok'))
    assert model.run(src, {}, {}, False) == 'ok'
    assert peer.recv() == ({}, {})
    assert model.shared[:] == bytes([10*i+1])*3 + b'\0' + bytes([10*i+2])*3 + b'\0'


def test_worker_gc_runs_only_at_frame_boundaries(monkeypatch):
  from openpilot.selfdrive.modeld import sunny_worker
  calls = []
  monkeypatch.setattr(sunny_worker, 'gc', SimpleNamespace(collect=lambda: calls.append('collect'),
                                                         freeze=lambda: calls.append('freeze'),
                                                         disable=lambda: calls.append('disable')))
  schedule = sunny_worker.FrameGC()
  for _ in range(99):
    schedule.after_send()
  assert calls == ['collect', 'freeze', 'disable']
  for _ in range(101):
    schedule.after_send()
  assert calls == ['collect', 'freeze', 'disable', 'collect', 'collect']


def wait_for_reader(model):
  deadline = time.monotonic() + 2
  while model.responses.empty():
    assert time.monotonic() < deadline
    time.sleep(.001)


def test_tw_waits_for_first_projection_then_fails_closed(pair, monkeypatch):
  model, peer, _ = pair
  model.waiting_for_tw_projection = True
  model.projection_start = None
  zero = dict.fromkeys(model.vision_input_names, [[0.] * 3] * 3)
  now = [5.]
  monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: now[0]))
  assert model.run({}, zero, {}, False) is None and not peer.poll()
  now[0] += 2
  with pytest.raises(TimeoutError, match='calibration'):
    model.run({}, zero, {}, False)
  assert model.shared is None


def test_prepare_frame_then_late_first_output(pair):
  model, peer, frame = pair
  peer.send((True, 'prepared'))
  assert frame(1, prepare=True) is None
  peer.recv()
  assert frame(2) is None
  peer.recv()
  # Another camera pair arrives while the worker is reading frame two.
  assert frame(3) is None
  assert model.shared[:] == bytes([2]) * 8
  assert not peer.poll()
  peer.send((True, 'late prediction'))
  peer.send((True, 'new camera history'))
  wait_for_reader(model)
  assert frame(4) is None
  peer.recv()
  assert model.shared[:] == bytes([4]) * 8
  peer.send((True, 'current prediction'))
  assert frame(5) == 'current prediction'
  peer.recv()
  with pytest.raises(TimeoutError):
    frame(6)
  assert model.shared is None


def test_unresponsive_startup_closes_before_reusing_buffers(pair, monkeypatch):
  model, peer, frame = pair
  monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: 10.))
  assert frame(1) is None
  peer.recv()
  monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: 10. + runner.STARTUP_DRAIN_TIMEOUT))
  with pytest.raises(TimeoutError, match='startup inference'):
    frame(2)
  assert model.connection is None


def test_late_worker_error_is_not_accepted(pair):
  model, peer, frame = pair
  assert frame(1) is None
  peer.recv()
  peer.send((False, 'GPU fault'))
  wait_for_reader(model)
  with pytest.raises(RuntimeError, match='GPU fault'):
    frame(2)
  assert model.connection is None


def test_successful_first_output_keeps_runtime_timeout(pair):
  model, peer, frame = pair
  peer.send((True, 'valid'))
  assert frame(1) == 'valid'
  peer.recv()
  # A stalled worker can write the IPC header without delivering the prediction.
  if os.name == 'nt':
    sock = socket.socket(fileno=peer.fileno())
    try:
      sock.sendall(struct.pack('!i', 1024))
    finally:
      sock.detach()
  else:
    os.write(peer.fileno(), struct.pack('!i', 1024))
  with pytest.raises(TimeoutError):
    frame(2)
  assert model.connection is None


def test_watchdog_exit_is_distinct_from_a_corrupt_response(pair):
  model, peer, _ = pair
  peer.close()
  model.usbgpu = True
  model.process = SimpleNamespace(pid=-1, poll=lambda: 78)
  try:
    with pytest.raises(RuntimeError, match='Chestnut power watchdog'):
      model.receive(1)
  finally:
    model.process = None


@pytest.mark.skipif(os.name != 'posix', reason='Linux Chestnut watchdog')
@pytest.mark.parametrize('pid,status,expected', [
  (170, None, 'watchdog_bus_busy'), (170, 78, 'watchdog_bus_busy'), (170, 0, 'watchdog_bus_busy'),
  (171, 78, 'power_watchdog'), (171, None, 'worker_connection'), (170, 1, 'worker_connection'),
])
def test_watchdog_eof_race(pair, tmp_path, monkeypatch, pid, status, expected):
  from openpilot.common import egpu_diagnostics as diag
  model, peer, _ = pair
  marker = tmp_path / 'trip'
  marker.write_bytes(b'170:bus busy')
  monkeypatch.setattr(diag, 'WATCHDOG_TRIP', marker)
  model.usbgpu = True
  model.process = SimpleNamespace(pid=pid, poll=lambda: status)
  peer.close()
  try:
    with pytest.raises(RuntimeError) as failure:
      model.receive(1)
    assert runner.catalog.failure_code(failure.value) == expected
    with pytest.raises((RuntimeError, ConnectionError)) as send_failure:
      model._send('reset')
    assert runner.catalog.failure_code(send_failure.value) == expected
  finally:
    model.process = None


def test_corrupt_response_fails_immediately(pair):
  model, peer, frame = pair
  peer.send_bytes(b'not a prediction')
  with pytest.raises(RuntimeError, match='worker response failed'):
    frame(1)
  assert model.connection is None


def test_internal_model_never_uses_startup_grace(pair):
  model, _, frame = pair
  model.startup_grace_available = False
  with pytest.raises(TimeoutError):
    frame(1)
  assert model.connection is None


@pytest.mark.parametrize('elapsed,late', [(.034, False), (.049, False), (.050, True), (.051, True)])
def test_springbok_budget_includes_ipc_and_first_frame(pair, monkeypatch, elapsed, late):
  model, peer, frame = pair
  model.springbok, model.startup_grace_available = True, False
  now = iter([1., 1.005, 1.+elapsed])
  monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: next(now)))

  def result(timeout):
    assert timeout == pytest.approx(.045)
    return 'fresh'
  model.receive = result
  if late:
    with pytest.raises(TimeoutError, match='one model interval'):
      frame(1)
    assert model.shared is None and model.drain_deadline is None
  else:
    assert frame(1) == 'fresh'


@pytest.mark.parametrize('suffix', ['', ' private', 'x' * 200])
def test_power_timing_passes_only_numeric_stages(pair, monkeypatch, suffix):
  model, peer, _ = pair
  model.usbgpu = True
  model.process = SimpleNamespace(pid=172, poll=lambda: None)
  monkeypatch.setattr(runner, 'watchdog_reason', lambda pid: 'late check' if pid == 172 else None)
  detail = 'total_us=36000 sample_us=50 smu_us=20000 derate_us=0 ppt_us=15000'
  peer.send((False, f'Chestnut interlock: late power check ({detail}{suffix})'))
  try:
    with pytest.raises(RuntimeError) as failure:
      model.receive(1)
    assert str(failure.value) == 'Chestnut power watchdog stopped worker (late check)' + ('' if suffix else ' ' + detail)
    assert runner.catalog.failure_code(failure.value) == 'watchdog_late_check'
  finally:
    model.process = None
