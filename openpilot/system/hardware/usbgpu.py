import os
import struct
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from openpilot.common.basedir import BASEDIR


USBGPU_FW_VERSION = "ed4e39b7"
USBGPU_USB_IDS = ((0xADD1, 0x0001), (0x3801, 0x0001))
USB_DEVICES_PATH = Path("/sys/bus/usb/devices")
USBGPU_CHECK_ATTEMPTS = 2
USBGPU_CHECK_RETRY_INTERVAL = 1.0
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
  return product == f"custom {USBGPU_FW_VERSION}-CLEAN"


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


def usbgpu_status(compiled: bool, loading: bool, active: bool, startup_failed: bool,
                  devices_path: Path = USB_DEVICES_PATH, compile_pending: bool = False) -> str:
  devices = get_usbgpu_devices(devices_path)
  if not devices:
    return "not detected"
  if len(devices) != 1:
    return "multiple devices"

  device = devices[0]
  if device.speed_mbps < 5000:
    return f"slow USB ({device.speed_mbps} Mbps)"
  if not is_current_usbgpu_firmware(device.product):
    return "firmware mismatch"
  if startup_failed:
    return "startup failed"
  if loading:
    return "loading"
  if compile_pending:
    return "reboot to compile"
  if active:
    return "active"
  if not compiled:
    return "model not compiled"
  return "ready"


def usbgpu_badge_state(compiled: bool, loading: bool, active: bool, startup_failed: bool,
                       compile_pending: bool = False) -> str:
  """Return the prioritized on-road badge state shared by C3 and mici."""
  if startup_failed:
    return "error"
  if loading:
    return "loading"
  if compile_pending:
    return "compile_pending"
  if active:
    return "active"
  if not compiled:
    return "not_compiled"
  return "ready"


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


def usbgpu_power_snapshot(devices_path: Path = USB_DEVICES_PATH) -> tuple[str | None, dict]:
  """Read the bridge and supply once, preserving only the values actually measured."""
  device = get_usbgpu_device(devices_path)
  if device is None:
    return "USB not connected", {}
  sample = {"bridge_mbps": device.speed_mbps, "firmware": device.product}
  if device.speed_mbps < 5000:
    return f"USB link {device.speed_mbps} Mbps", sample
  if not is_current_usbgpu_firmware(device.product):
    return "firmware mismatch", sample

  try:
    status = get_usbgpu_power_status()
  except Exception as exc:
    return f"power status unavailable: {exc}", sample
  if status is None:
    return "USB not connected", sample
  sample.update(voltage_mv=status.voltage_mv, current_ma=status.current_ma, fault=status.fault)
  return status.supply_problem(), sample


def check_usbgpu_power(devices_path: Path = USB_DEVICES_PATH) -> str | None:
  """Check switched GPU power without changing PCIe or USB bridge state."""
  problem, _ = usbgpu_power_snapshot(devices_path)
  return problem


def check_usbgpu(devices_path: Path = USB_DEVICES_PATH, timeout: float = 15.0,
                 require_clean_link: bool = True) -> str | None:
  """Run an offroad GPU check, optionally treating any recoverable link error as fatal."""
  device = get_usbgpu_device(devices_path)
  if device is None:
    return "USB not connected"
  if device.speed_mbps < 5000:
    return f"USB link {device.speed_mbps} Mbps"
  if not is_current_usbgpu_firmware(device.product):
    return "firmware mismatch"
  link_errors = device.link_error_count

  env = os.environ.copy()
  python_paths = [os.path.join(BASEDIR, "tinygrad_repo"), BASEDIR]
  python_paths.extend(path for path in env.get("PYTHONPATH", "").split(os.pathsep) if path)
  env.update({"DEV": "USB+AMD:LLVM", "GMMU": "0", "PYTHONPATH": os.pathsep.join(dict.fromkeys(python_paths))})
  code = "from tinygrad import Tensor; x = Tensor.rand(1 << 20).realize(); [x.numpy() for _ in range(8)]"
  for attempt in range(USBGPU_CHECK_ATTEMPTS):
    try:
      result = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True,
                              timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
      return "GPU check timed out"

    if result.returncode == 0:
      break

    output = f"{result.stdout}\n{result.stderr}".lower()
    pcie_not_ready = "pcie link not up" in output or "read(0xb450" in output
    if pcie_not_ready and attempt + 1 < USBGPU_CHECK_ATTEMPTS:
      # Retry in a fresh process, matching modeld's proven USB-PD startup path.
      time.sleep(USBGPU_CHECK_RETRY_INTERVAL)
      continue
    return "12V / PCIe not ready" if pcie_not_ready else "GPU incompatible"

  device_after = get_usbgpu_device(devices_path)
  if device_after is None:
    return "USB disconnected during GPU check"
  if require_clean_link and device_after.link_error_count > link_errors:
    return "USB link errors"
  return None
