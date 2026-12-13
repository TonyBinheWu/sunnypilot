"""Power settings for the isolated Chestnut driving-model workers."""
import os

from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.selfdrive.modeld.egpu_usb_wait import RUNTIME_SHA


def n16_chestnut_runtime(manifest):
  return manifest.get('gpu_arch') == 'gfx1200' and manifest.get('runtime', {}).get('sha256') == RUNTIME_SHA


def _toyota_vehicle():
  # Model loading can precede fingerprinting. Never block camera/model startup,
  # and do not use the last vehicle to select a power profile during a new drive.
  try:
    from openpilot.common.params import Params
    params = Params()
    name = params.get('CarName')
    if name and not name.startswith(('TOYOTA_', 'LEXUS_')):
      return False
    data = params.get('CarParams')
    if not data:
      if params.get_bool('IsOnroad') or not name:
        return False
      data = params.get('CarParamsPersistent')
    if data:
      from openpilot.cereal import car
      with car.CarParams.from_bytes(data) as cp:
        return (not cp.notCar and cp.brand == 'toyota' and cp.carFingerprint.startswith(('TOYOTA_', 'LEXUS_'))
                and (not name or name == cp.carFingerprint))
  except Exception:
    # Missing native modules during a build or unreadable CarParams must not disable the eGPU.
    pass
  return False


def chestnut_power_env():
  overrides = {key: os.environ[key] for key in ('AM_POWER_LIMIT', 'AM_PERF_LEVEL') if key in os.environ}
  # In the pinned N16 and sunnypilot runtimes a positive limit selects automatic clocks.
  # Preserve the entire user profile, including an explicit zero or a clocks-only override.
  return overrides or ({'AM_POWER_LIMIT': '150'} if _toyota_vehicle() else {})


def configure_chestnut_power():
  profile = chestnut_power_env()
  if profile:
    os.environ.update(profile)
    log_event('chestnut_power_request', **profile)
  else:
    log_event('chestnut_driver_default')
