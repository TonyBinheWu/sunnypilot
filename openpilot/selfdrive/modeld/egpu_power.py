"""Set the worker profile before tinygrad caches its environment."""
import os

from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.selfdrive.modeld.egpu_power_guard import MAX_PPT_W, PowerFault, preflight


def chestnut_power_env():
  # Neither a stale fingerprint nor a clocks-only override authorizes higher power.
  raw = os.environ.get('AM_POWER_LIMIT', str(MAX_PPT_W))
  if not raw.isascii() or not raw.isdecimal() or len(raw) > 4 or int(raw) <= 0:
    raise PowerFault('invalid power override')
  return {'AM_POWER_LIMIT': str(min(int(raw), MAX_PPT_W)), 'AM_PERF_LEVEL': 'auto'}


def configure_chestnut_power():
  profile = chestnut_power_env()
  preflight()
  os.environ.update(profile)
  log_event('chestnut_power_request', **profile)
  return int(profile['AM_POWER_LIMIT'])
