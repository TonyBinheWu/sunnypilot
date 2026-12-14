import ctypes
from types import SimpleNamespace

import pytest

from tinygrad.runtime.support import usb


@pytest.fixture
def bridge(monkeypatch):
  commands, writes = [], []
  def control(handle, kind, op, sectors, slots, *args):
    assert (kind, op) == (0x40, 0xf2)
    commands.append((sectors, slots))
    return 0
  def bulk(ep, payload):
    assert ep == 2
    writes.append(payload)
  monkeypatch.setattr(usb.libusb, "libusb_control_transfer", control)
  c = usb.CustomASM24Controller.__new__(usb.CustomASM24Controller)
  c.usb = SimpleNamespace(handle=None, _bulk_out=bulk, _bulk_in=lambda ep, n, timeout: memoryview(bytes(n)))
  return c, commands, writes


@pytest.mark.parametrize("n", [1, 511, 512, 513, 16384, 16385, 262144, 524287, 524288])
def test_sram_transfer(bridge, n):
  c, commands, writes = bridge
  src = bytearray([93]) * n
  view = usb.USBMMIOInterface(c, 0xf000, n, "B", pcimem=False)
  view[:] = memoryview(src)
  sectors, slots = (n + 511) // 512, ((n + 16383) // 16384) << 8
  assert bytes(writes[0]) == src + bytes(sectors * 512 - n)
  if not n % 512:
    assert writes[0].obj is src
  c.scsi_read_arm(n)
  assert len(c.scsi_read(n)) == n
  assert commands == [(sectors, slots), (sectors | 0x8000, slots)]


@pytest.mark.parametrize("size", [0, 524289])
def test_invalid_size_before_usb(bridge, size):
  c, commands, writes = bridge
  for run in (lambda: c.scsi_write(bytes(size)), lambda: c.scsi_read_arm(size), lambda: c.scsi_read(size)):
    with pytest.raises(ValueError):
      run()
  assert not commands and not writes


def test_short_transfers_rejected(bridge, monkeypatch):
  c = bridge[0]
  c.usb._bulk_in = lambda ep, n, timeout: memoryview(bytes(n - 1))
  with pytest.raises(RuntimeError, match="short"):
    c.scsi_read(513)
  dev = usb.USB3.__new__(usb.USB3)
  dev.handle, dev._transferred = None, ctypes.c_int()
  dev._bulk_out_buf, dev._bulk_out_mv = usb.alloc_cbuffer(512)
  monkeypatch.setattr(usb.libusb, "libusb_bulk_transfer", lambda *args: 0)
  with pytest.raises(RuntimeError, match="short"):
    dev._bulk_out(2, bytes(512))


def test_firmware_scope():
  for product, expected in [("custom 8516b768-CLEAN", 512), ("custom unknown", 256), ("legacy", 256)]:
    assert usb.usb_copy_window(SimpleNamespace(product=product, is_custom=product.startswith("custom"))) == expected * 1024
