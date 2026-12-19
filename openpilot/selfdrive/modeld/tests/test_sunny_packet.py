from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.modeld.sunny_runner import SunnyModelState
from openpilot.selfdrive.modeld.sunny_worker import bind_camera_packet, plane_span


@pytest.mark.parametrize('native,chestnut,sampled,want', [
  (True, False, False, 6), (False, False, False, None), (True, True, True, 6),
  (True, False, True, 6), (False, True, False, 6)])
def test_omit_padding_only_for_bounded_consumers(native, chestnut, sampled, want):
  a = SimpleNamespace(is_native=native, chestnut=chestnut, nv12_info=(2, 2, 1, 10),
                      warp_frame_size=2 if sampled else 6, frame_copy_size=6)
  engine = SimpleNamespace(adapter=a, sampler=SimpleNamespace(length=6))
  assert plane_span(engine, sampled, 10) == want
  assert plane_span(engine, sampled, 9) is None
  a.nv12_info = (3, 2, 1, 10)
  assert plane_span(engine, sampled, 10) is None


@pytest.mark.parametrize('count', [-1, 5, 7, 6., True])
def test_reject_mismatched_plane_count(count):
  model = object.__new__(SunnyModelState)
  model.size, model.shared = 10, bytearray(20)
  with pytest.raises(ValueError, match='layout'):
    model._accept_layout({'views': [], 'plane_bytes': count}, 6)


class Host:
  def __init__(self, buf, *, device):
    assert device == 'NPY'
    self.buf = buf

  def realize(self):
    return self

  def _buffer(self):
    return self

  def as_memoryview(self, *, allow_zero_copy):
    assert allow_zero_copy
    return memoryview(self.buf)


def adapter(native, planes):
  old = np.zeros(128+planes*2, np.uint8)
  frames = old[128:].reshape(2, planes)
  names = ['img', 'big_img']
  return SimpleNamespace(chestnut=True, is_native=native, frame_copy_size=planes, split=[], warp_frame_size=planes,
                         _road_key=names[0], _wide_key=names[1], _vision_input_names=names,
                         numpy_inputs={'tfm': old[:72].view(np.float32).reshape(2, 3, 3)}, frames=frames,
                         packed_input=old, frame_slots=dict(zip(names, frames, strict=True)), input_queues={'packed_npy_inputs': None})


@pytest.mark.parametrize('native', [True, False])
def test_packet_uses_live_pair_and_preserves_metadata(native):
  a = adapter(native, 256)
  shared = bytearray(1024)
  head = bind_camera_packet(a, shared, 256, Host)
  assert head == 128
  host = a.host if native else a.input_queues['packed_npy_inputs']
  for i in range(4):
    a.numpy_inputs['tfm'].fill(4+i)
    shared[head:head+256] = bytes([i])*256
    shared[head+256:head+512] = bytes([i+20])*256
    assert (host.buf[:72].view(np.float32) == 4+i).all()
    assert (host.buf[head:head+256] == i).all() and (host.buf[head+256:] == i+20).all()
    assert not any(shared[head+512:])


@pytest.mark.parametrize('reason', ['split', 'small', 'size', 'header', 'reversed', 'copy', 'light'])
def test_packet_falls_back_without_partial_binding(reason):
  a = adapter(True, 256)
  shared = bytearray(1024)
  cls = Host
  if reason == 'split':
    a.split = ['frame']
  elif reason == 'small':
    a.chestnut = False
  elif reason == 'size':
    shared = bytearray(639)
  elif reason == 'header':
    a.numpy_inputs['tfm'] = a.packed_input[110:140]
  elif reason == 'reversed':
    a.frames = a.frames[::-1]
  elif reason == 'copy':
    def cls(buf, **kw):
      return Host(buf.copy(), **kw)
  elif reason == 'light':
    a.numpy_inputs['light_img'] = a.packed_input[:10]
  old = a.packed_input
  assert bind_camera_packet(a, shared, 256, cls) is None
  assert a.packed_input is old and not hasattr(a, 'host')


@pytest.mark.parametrize('offset', [-1, True, 513, 65537, 1.5])
def test_parent_rejects_invalid_camera_offsets(offset):
  model = object.__new__(SunnyModelState)
  model.usbgpu, model.shared = True, bytearray(1024)
  with pytest.raises(ValueError, match='layout'):
    model._accept_layout({'views': [], 'packet_offset': offset}, 256)
