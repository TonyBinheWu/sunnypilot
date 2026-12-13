import os
import subprocess
import sys
import time
from pathlib import Path

from openpilot.common.basedir import BASEDIR
from openpilot.common.chestnut_usb import (USB_DEVICES_PATH, get_usbgpu_device, get_usbgpu_devices,
                                           get_usbgpu_power_status, is_current_usbgpu_firmware)
from openpilot.common.chestnut_usb import (USBGPU_FW_VERSION as USBGPU_FW_VERSION, USBGPU_USB_IDS as USBGPU_USB_IDS,
                                           USBGPU_MIN_POWER_MV as USBGPU_MIN_POWER_MV, UsbGpuDevice as UsbGpuDevice,
                                           UsbGpuPowerStatus as UsbGpuPowerStatus)

USBGPU_CHECK_ATTEMPTS = 2
USBGPU_CHECK_RETRY_INTERVAL = 1.0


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
  code = "from openpilot.selfdrive.modeld.egpu_power_guard import diagnostic_load; diagnostic_load()"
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
