"""USB enumeration and telemetry shared with the isolated lat2v interpreter."""
from dataclasses import dataclass
from pathlib import Path
import struct

USBGPU_FW_VERSION = "ed4e39b7"
USBGPU_USB_IDS = ((0xADD1, 0x0001), (0x3801, 0x0001))
USB_DEVICES_PATH = Path("/sys/bus/usb/devices")
USBGPU_MIN_POWER_MV = 8000


@dataclass(frozen=True)
class UsbGpuDevice:
  sysfs_name: str
  vendor_id: int
  product_id: int
  speed_mbps: int
  manufacturer: str
  product: str
  busnum: int
  devnum: int
  link_error_count: int


@dataclass(frozen=True)
class UsbGpuPowerStatus:
  voltage_mv: int
  current_ma: int
  fault: bool

  def supply_problem(self) -> str | None:
    if self.fault:
      return f"eGPU power fault ({self.voltage_mv} mV, {self.current_ma} mA)"
    if self.voltage_mv < USBGPU_MIN_POWER_MV:
      return f"12V off ({self.voltage_mv} mV)"
    return None


def _read(path: Path) -> str:
  try:
    return path.read_text().strip()
  except OSError:
    return ""


def _read_int(path: Path, base: int = 10) -> int:
  try:
    return int(_read(path), base)
  except ValueError:
    return 0


def is_current_usbgpu_firmware(product: str) -> bool:
  # 8516b768 adds failed PCIe read detection with the same status ABI.
  # Keep the bundled flash image pinned separately. Never accept arbitrary builds.
  return product in (f"custom {USBGPU_FW_VERSION}-CLEAN", "custom 8516b768-CLEAN")


def _controller(device: Path) -> Path | None:
  try:
    return next((parent for parent in device.resolve().parents if parent.name.endswith(".ssusb")), None)
  except OSError:
    return None


def get_usbgpu_devices(devices_path: Path = USB_DEVICES_PATH) -> list[UsbGpuDevice]:
  devices: list[UsbGpuDevice] = []
  try:
    paths = sorted(devices_path.glob("*"), key=lambda path: path.name)
  except OSError:
    return devices

  for path in paths:
    vendor_id = _read_int(path / "idVendor", 16)
    product_id = _read_int(path / "idProduct", 16)
    if (vendor_id, product_id) not in USBGPU_USB_IDS:
      continue
    controller = _controller(path)
    devices.append(UsbGpuDevice(
      sysfs_name=path.name,
      vendor_id=vendor_id,
      product_id=product_id,
      speed_mbps=_read_int(path / "speed"),
      manufacturer=_read(path / "manufacturer"),
      product=_read(path / "product"),
      busnum=_read_int(path / "busnum"),
      devnum=_read_int(path / "devnum"),
      link_error_count=_read_int(controller / "portli", 0) & 0xFFFF if controller is not None else 0,
    ))
  return devices


def get_usbgpu_device(devices_path: Path = USB_DEVICES_PATH) -> UsbGpuDevice | None:
  devices = get_usbgpu_devices(devices_path)
  return devices[0] if len(devices) == 1 else None


def get_usbgpu_power_status(timeout_ms: int = 2000) -> UsbGpuPowerStatus | None:
  """Read the custom bridge INA231/BOB status without starting the GPU."""
  import usb.core
  import usb.util

  device = None
  try:
    for vendor_id, product_id in USBGPU_USB_IDS:
      device = usb.core.find(idVendor=vendor_id, idProduct=product_id)
      if device is not None:
        break
    if device is None:
      return None

    # Firmware vendor request 0xC0 returns uint16 mV, int16 mA, bool fault.
    raw = bytes(device.ctrl_transfer(0xC0, 0xC0, 0, 0, 8, timeout=timeout_ms))
    if len(raw) < 5:
      raise RuntimeError(f"short eGPU power status ({len(raw)} bytes)")
    voltage_mv, current_ma, fault = struct.unpack_from("<HhB", raw)
    return UsbGpuPowerStatus(voltage_mv, current_ma, bool(fault))
  finally:
    if device is not None:
      usb.util.dispose_resources(device)


def link_report(devices_path: Path = USB_DEVICES_PATH) -> dict:
  """On demand only. A root port's capability is never the endpoint's negotiated speed."""
  devices = get_usbgpu_devices(devices_path)
  if len(devices) != 1:
    return {'state': 'multiple' if devices else 'absent', 'bridge_mbps': None}
  d = devices[0]
  # E.g. 4-1.2.3 traverses usb4, 4-1, 4-1.2, then 4-1.2.3.
  hubs = []
  node = d.sysfs_name
  while '.' in node:
    node = node.rsplit('.', 1)[0]
    hubs.insert(0, _read_int(devices_path / node / 'speed') or None)
  root = _read_int(devices_path / f'usb{d.busnum}' / 'speed') or None
  state = 'ready'
  if not is_current_usbgpu_firmware(d.product):
    state = 'firmware'
  elif d.speed_mbps < 5000:
    state = 'slow'
  elif any(rate and rate < d.speed_mbps for rate in [root, *hubs]):
    state = 'inconsistent'
  elif d.speed_mbps < 10000:
    state = 'root_5g' if root == 5000 else 'hub_5g' if 5000 in hubs else 'link_5g'
  return {'state': state, 'bridge_mbps': d.speed_mbps or None, 'root_mbps': root, 'hub_mbps': hubs,
          'root_link_errors': d.link_error_count}


def verified_handle(usb, libusb, devices_path: Path = USB_DEVICES_PATH):
  """Match the worker's actual libusb handle to the single enumerated bridge."""
  if not usb.handle or not is_current_usbgpu_firmware(getattr(usb, 'product', '')) or getattr(usb, 'is_custom', True) is not True:
    return False
  bridge = get_usbgpu_device(devices_path)
  dev = libusb.libusb_get_device(usb.handle)
  return bool(dev and bridge and bridge.product == usb.product and bridge.speed_mbps >= 5000 and
              bridge.busnum > 0 and bridge.devnum > 0 and
              libusb.libusb_get_bus_number(dev) == bridge.busnum and libusb.libusb_get_device_address(dev) == bridge.devnum and
              libusb.libusb_get_device_speed(dev) >= libusb.LIBUSB_SPEED_SUPER)
