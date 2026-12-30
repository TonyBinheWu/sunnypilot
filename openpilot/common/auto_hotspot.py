"""Policy for explicitly enabled SIM-backed sharing; no network mutations here."""
import ipaddress
import json
from pathlib import Path

MODEM_STATE_PATH = Path('/dev/shm/modem')
# SIMs comma sells with its own data plan: Webbing, and the US ones before it.
COMMA_ICCID_PREFIXES = ('8985235', '8901')


def sim_ready(state):
  # The modem service of AGNOS 20 reports no sim_state, only what it read from the SIM.
  return (state.get('sim_state') or ('READY' if state.get('iccid') or state.get('mcc_mnc') else 'ABSENT'))=='READY'


def own_sim(path=MODEM_STATE_PATH):
  """A SIM the user brought, so its data is theirs to share whatever the comma account says."""
  try:
    iccid=json.loads(path.read_text()).get('iccid') or ''
    return bool(iccid) and not iccid.startswith(COMMA_ICCID_PREFIXES)
  except (OSError, ValueError, AttributeError):
    return False


def cellular_ready(now, path=MODEM_STATE_PATH):
  try:
    state=json.loads(path.read_text())
    ip=ipaddress.IPv4Address(state.get('ip_address', ''))
    return (sim_ready(state) and state.get('connected') is True
            and 0 <= now-float(state['seconds_since_boot']) <= 15
            and not ip.is_unspecified and not ip.is_loopback and not ip.is_multicast and not ip.is_link_local)
  except (OSError, ValueError, TypeError, KeyError):
    return False


class AutoHotspotPolicy:
  def __init__(self):
    self.owned=False
    self.paused=False
    self.next_attempt=0.
    self.failures=0

  def manual(self, active):
    self.paused=not active
    if not active:
      self.owned=False

  def step(self, *, enabled, cellular, active, now, radio_busy=False):
    if not enabled:
      stop=self.owned and active
      self.owned=False;self.paused=False;self.failures=0;self.next_attempt=0.
      return 'stop' if stop else 'disabled'
    if self.paused:
      return 'manual_pause'
    if active and (cellular or self.owned):
      self.owned=True;self.failures=0
      return 'share'
    if not cellular:
      return 'waiting_cellular'
    if radio_busy:
      return 'radio_busy'
    if now < self.next_attempt:
      return 'connecting'
    self.owned=True
    self.next_attempt=now+min(60,10*2**min(self.failures,3))
    self.failures+=1
    return 'activate'
