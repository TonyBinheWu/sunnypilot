import mmap
from multiprocessing.connection import Connection, Pipe
import os
import queue
import socket
import struct
import threading
import time
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.modeld import sunny_runner as runner, sunny_worker


@pytest.mark.parametrize('dims', [(1344, 760), (1928, 1208)])
@pytest.mark.parametrize('mode', ['native', 'legacy_usb', 'legacy_local', 'old_worker', 'full_peer', 'full_warp'])
def test_nv12_copy_contract(dims, mode):
  info = runner.get_nv12_info(*dims)
  stride, y, uv, size = info
  planes = stride * (y + uv)
  adapter = SimpleNamespace(nv12_info=info, frame_copy_size=planes,
                            is_native=mode not in ('legacy_usb', 'legacy_local'),
                            chestnut=mode == 'legacy_usb', warp_frame_size=size if mode == 'full_warp' else planes)
  if adapter.chestnut:
    adapter.frame_slots = {}
  count = sunny_worker.camera_bytes(adapter, size)
  model = object.__new__(runner.SunnyModelState)
  model.dims, model.stride, model.uv_offset, model.size = dims, stride, stride * y, size
  model.image_owner = SimpleNamespace(copy_size=size) if mode == 'full_peer' else None
  model._accept_layout(['nav_map'] if mode == 'old_worker' else {'views': ['nav_map'], 'camera_bytes': count})
  expected = planes if mode in ('native', 'legacy_usb') else size
  assert model.copy_size == expected and model.views == {'nav_map': None}
  with mmap.mmap(-1, 2 * size) as model.shared:
    frames = {name: SimpleNamespace(width=dims[0], height=dims[1], stride=stride, uv_offset=stride * y,
                                    data=bytes([i + 1]) * size) for i, name in enumerate(model.vision_input_names)}
    model.stage(frames)
    for i, name in enumerate(model.vision_input_names):
      offset = i * size
      assert model.shared[offset:offset+expected] == frames[name].data[:expected]
      assert model.shared[offset+expected:offset+size] == bytes(size-expected)
    frames['big_img'].data = frames['big_img'].data[:-1]
    with pytest.raises(ValueError):
      model.stage(frames)
    frames['img'].stride -= 1
    with pytest.raises(ValueError, match='layout'):
      model.stage(frames)


def test_invalid_nv12_contract_rejected():
  model = object.__new__(runner.SunnyModelState)
  model.dims = (1344, 760)
  info = runner.get_nv12_info(*model.dims)
  model.size = info[3]
  for count in (-1, 0, True, model.size - 1, model.size + 1, float(model.size)):
    with pytest.raises(ValueError, match='length'):
      model._accept_layout({'views': [], 'camera_bytes': count})
  with pytest.raises(ValueError, match='mismatch'):
    sunny_worker.camera_bytes(SimpleNamespace(nv12_info=info), model.size-1)


@pytest.fixture
def pair():
  parent, child = Pipe() if os.name == "nt" else socket.socketpair()
  model = object.__new__(runner.SunnyModelState)
  model.usbgpu = True
  model.connection, peer = (parent, child) if os.name == "nt" else (Connection(parent.detach()), Connection(child.detach()))
  model.responses = queue.SimpleQueue()
  reader = threading.Thread(target=runner.read_responses, args=(model.connection, model.responses), daemon=True)
  reader.start()
  model.process = None
  model.shared = mmap.mmap(-1, 8)
  model.dims, model.stride, model.uv_offset, model.size = (2, 1), 2, 2, 4
  model.key = 'test-big'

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


def test_late_first_output_retires_worker_without_reusing_buffers(pair):
  model, peer, frame = pair
  peer.send((True, 'prepared'))
  assert frame(1, prepare=True) is None
  peer.recv()
  with pytest.raises(TimeoutError):
    frame(2)
  assert model.connection is model.shared is None


def test_unresponsive_startup_closes_before_reusing_buffers(pair):
  model, _, frame = pair
  with pytest.raises(TimeoutError):
    frame(1)
  assert model.connection is None


def test_worker_error_is_not_accepted(pair):
  model, peer, frame = pair
  peer.send((False, 'GPU fault'))
  wait_for_reader(model)
  with pytest.raises(RuntimeError, match='GPU fault'):
    frame(1)
  assert model.connection is None


def test_successful_first_output_keeps_runtime_timeout(pair):
  model, peer, frame = pair
  peer.send((True, 'valid'))
  assert frame(1) == 'valid'
  peer.recv()
  # A stalled worker can write the IPC header without delivering the prediction.
  if os.name != 'nt':  # Windows Pipe uses message mode.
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
  model.usbgpu = False
  with pytest.raises(TimeoutError):
    frame(1)
  assert model.connection is None


def test_usb_dispatch_stall_cannot_hold_the_model_loop(pair):
  model, _, frame = pair
  entered, release = threading.Event(), threading.Event()
  def blocked_send(request):
    entered.set()
    release.wait(2)
  # Model a peer that stops reading mid-request. Keep the real response
  # reader and IPC close path. Dispatch must not require the peer to drain.
  model.connection = SimpleNamespace(send=blocked_send, close=model.connection.close)
  sender = model.sender = runner.Sender(model)
  try:
    with pytest.raises(TimeoutError):
      frame(1)
    assert entered.is_set() and sender.worker.is_alive() and model.sender is None
    assert model.connection is model.shared is None
  finally:
    release.set()
    sender.worker.join(2)
  assert not sender.worker.is_alive()


def test_usb_dispatch_failure_is_delivered_to_waiting_runner(pair):
  model, _, frame = pair
  def disconnected(request):
    raise BrokenPipeError
  model.connection = SimpleNamespace(send=disconnected, close=model.connection.close)
  sender = model.sender = runner.Sender(model)
  with pytest.raises(RuntimeError, match='dispatch failed'):
    frame(1)
  sender.worker.join(2)
  assert not sender.worker.is_alive() and model.sender is None
