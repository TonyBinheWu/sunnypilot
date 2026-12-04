"""Power settings for the isolated Chestnut driving-model workers."""
import os

from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.selfdrive.modeld.egpu_usb_wait import RUNTIME_SHA


def n16_chestnut_runtime(manifest):
  return manifest.get('gpu_arch') == 'gfx1200' and manifest.get('runtime', {}).get('sha256') == RUNTIME_SHA


def chestnut_power_env():
  overrides = {key: os.environ[key] for key in ('AM_POWER_LIMIT', 'AM_PERF_LEVEL') if key in os.environ}
  # In the pinned N16 and sunnypilot runtimes a positive limit selects automatic clocks.
  # Preserve the entire user profile, including an explicit zero or a clocks-only override.
  return overrides or {'AM_POWER_LIMIT': '150'}


def configure_chestnut_power():
  profile = chestnut_power_env()
  os.environ.update(profile)
  log_event('chestnut_power_request', **profile)
