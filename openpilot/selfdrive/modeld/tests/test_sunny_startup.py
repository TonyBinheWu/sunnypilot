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


@pytest.mark.parametrize('elapsed,late', [(.034, False), (.036, True)])
def test_springbok_budget_includes_ipc_and_first_frame(pair, monkeypatch, elapsed, late):
  model, peer, frame = pair
  model.springbok, model.startup_grace_available = True, False
  now = iter([1., 1.005, 1.+elapsed])
  monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: next(now)))

  def result(timeout):
    assert timeout == pytest.approx(.030)
    return 'fresh'
  model.receive = result
  if late:
    with pytest.raises(TimeoutError, match='35 ms'):
      frame(1)
    assert model.shared is None and model.drain_deadline is None
  else:
    assert frame(1) == 'fresh'


@pytest.mark.parametrize('reply', ['primed', 'unexpected', None])
def test_prime_after_standby_once_or_close(pair, reply):
  model, peer, _ = pair
  model.prime_pending = True
  probes = []
  model.camera_warp = lambda bufs, transforms, slot: probes.append(slot is not model.shared)
  if reply is not None:
    peer.send((True, reply))
  if reply == 'primed':
    assert model.prime_after_standby({}, {})
    assert peer.recv() == 'prime'
    assert not model.prime_after_standby({}, {})
    assert not peer.poll()
    assert probes == [True]
  else:
    with pytest.raises((RuntimeError, TimeoutError)):
      model.prime_after_standby({}, {})
    assert model.connection is None and model.shared is None


def test_packed_camera_handoff(pair):
  model, peer, frame = pair
  model.springbok, model.startup_grace_available = True, False

  def convert(bufs, transforms, shared):
    assert bufs['img'].data == bytes([3])*4
    shared[:] = b'prepared'

  model.camera_warp = convert
  peer.send((True, 'result'))
  assert frame(3) == 'result'
  assert peer.recv() == ({}, {'springbok_packed': True})
  assert model.shared[:] == b'prepared'
  assert model.completed_frames == 1


def test_springbok_startup_pair_restarts_only_prepublication_accounting():
  import ast
  from pathlib import Path
  module = ast.parse(Path(runner.__file__).with_name('modeld.py').read_text(encoding='utf-8'))
  branch, = [node for node in ast.walk(module) if isinstance(node, ast.If) and 'prime_after_standby' in ast.unparse(node.test)]
  assert 'usbgpu_startup_pending' in ast.unparse(branch.test)
  assert ast.unparse(branch.body[-2]) == 'run_count, last_vipc_frame_id = (0, meta_main.frame_id)'
  assert isinstance(branch.body[-1], ast.Continue)


def test_springbok_ring_mapping_bounded(monkeypatch):
  warp = object.__new__(runner.SpringbokCameraWarp)
  warp.started, warp.blobs = None, {}
  warp._prepare_lookup = lambda *args: None
  now = [10.]
  monkeypatch.setattr(runner, 'time', SimpleNamespace(monotonic=lambda: now[0]))
  warp._bind = lambda bufs, transforms: warp.blobs.update(bufs)
  assert not warp.prepare_ring({1: None, 2: None}, {}, 4)
  assert not warp.prepare_ring({1: None, 2: None}, {}, 4)
  assert warp.prepare_ring({3: None, 4: None}, {}, 4)
  now[0] += 1.
  assert warp.prepare_ring({}, {}, 36)


def test_lookup_reuses_only_indices_and_only_with_matching_calibration():
  import numpy as np
  warp = object.__new__(runner.SpringbokCameraWarp)
  tf = {k: np.eye(3, dtype=np.float32) for k in ('img', 'big_img')}
  warp.size = 3
  offsets = np.array([[1, 2], [2, 0]], np.intp)
  signature = warp._signature(tf)
  output = np.empty((2, 2), np.uint8)
  pair = dict(img=SimpleNamespace(data=b'abc'), big_img=SimpleNamespace(data=b'xyz'))
  warp._gather(pair, offsets, output)
  assert output.tobytes() == b'bczx'
  pair['img'].data = b'123'
  warp._gather(pair, offsets, output)
  assert output.tobytes() == b'23zx'
  tf['big_img'][0, 0] = np.nextafter(np.float32(1), np.float32(2))
  assert warp._signature(tf) != signature
  pair['big_img'].data = b'12'
  with pytest.raises(ValueError, match='size'):
    warp._gather(pair, offsets, output)


def test_no_policy_prime_during_camera_mapping(pair):
  model, peer, _ = pair
  model.prime_pending = True
  model.camera_warp = SimpleNamespace(prepare_ring=lambda *args: False)
  assert model.prime_after_standby({}, {}, 36)
  assert model.prime_pending and not peer.poll()


@pytest.mark.parametrize('paced', [True, False])
def test_springbok_warmup_does_not_burst(paced):
  from openpilot.selfdrive.modeld.sunny_worker import warmup_passes
  now = [0.]
  sleeps = []
  starts = []

  def wait(delay):
    sleeps.append(delay)
    now[0] += delay

  for i, _ in enumerate(warmup_passes(3, paced=paced, clock=lambda: now[0], sleep=wait)):
    starts.append(now[0])
    now[0] += [.1, .03, .01][i]
  assert starts == pytest.approx([0., .11, .16] if paced else [0., .10, .13])
  assert sleeps == pytest.approx([.01, .02, .04] if paced else [])
