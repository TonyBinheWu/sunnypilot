"""Set the worker profile before tinygrad caches its environment."""
import os

from openpilot.selfdrive.modeld.egpu_events import log_event
from openpilot.selfdrive.modeld.egpu_power_guard import PowerFault, power_limit, preflight


def chestnut_power_env():
  # Neither a stale fingerprint nor a clocks-only override authorizes higher power.
  limit = power_limit()
  if not limit:
    raise PowerFault('no qualified accessory supply')
  raw = os.environ.get('AM_POWER_LIMIT', str(limit))
  if not raw.isascii() or not raw.isdecimal() or len(raw) > 4 or int(raw) <= 0:
    raise PowerFault('invalid power override')
  return {'AM_POWER_LIMIT': str(min(int(raw), limit)), 'AM_PERF_LEVEL': 'auto'}


def configure_chestnut_power():
  profile = chestnut_power_env()
  preflight()
  os.environ.update(profile)
  log_event('chestnut_power_request', **profile)
  return int(profile['AM_POWER_LIMIT'])
