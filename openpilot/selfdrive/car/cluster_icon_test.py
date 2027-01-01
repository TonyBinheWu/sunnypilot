"""Shows in the EV6's cluster what the codes of a vehicle beside us look like, asked for on the settings page. Display only, in P.

0x1EA has three bits for it and only 1, a car, is known. The code is shown on the left and a car on the right, so that one can see that the test runs.
"""
import time
from pathlib import Path

from openpilot.selfdrive.carrot.bluetooth.model import atomic_json, read_json

ROOT = Path('/dev/shm/carrot-cluster-icons')
CODES = tuple(range(1, 8))
SHOWS, PAUSES, ONE = 3., 1., 10.  # s of each in a row, between two, and of a single one
ACCEPT = 1.


class IconCode(dict):
  """Takes the place of the slots of the scene, see _ev6_three_lane_message."""
  def __init__(self, code):
    super().__init__()
    self.code = code


class ClusterIconTest:
  def __init__(self, cp, root=ROOT, clock=time.monotonic):
    self.enabled = cp.carFingerprint == 'KIA_EV6' and not cp.passive
    self.root, self.started, self.handled = root, clock(), None
    self.plan, self.began, self.read_at, self.told_at, self.before = (), 0., -1e9, -1e9, None

  def _request(self, now):
    if now < self.read_at:
      return None
    self.read_at = now + .1
    value = read_json(self.root / 'request.json', {})
    stamp, codes = (value.get('stamp'), value.get('codes')) if isinstance(value, dict) else (None, None)
    if type(stamp) is not float or stamp == self.handled or stamp < self.started or not 0 <= now - stamp < ACCEPT or type(codes) is not list:
      return None
    self.handled = stamp
    return tuple(c for c in codes if type(c) is int and c in CODES)

  def _tell(self, now, code, reason=None):
    if now < self.told_at and reason is None:
      return
    self.told_at = now + .1
    try:
      atomic_json(self.root / 'state.json', {'stamp': now, 'request': self.handled, 'running': reason is None, 'code': code, 'reason': reason})
    except OSError:
      pass

  @staticmethod
  def _trouble(cs, engaged):
    checks = (cs.canValid and not cs.canTimeout, 'can'), (str(cs.gearShifter) == 'park', 'not_park'), (cs.standstill, 'moving'), (not engaged, 'openpilot')
    return next((reason for good, reason in checks if not good), None)

  def update(self, state, cs, engaged, now):
    """state: the car state that the cluster messages are made from. Its slots are put back at the end."""
    if not self.enabled:
      return
    try:
      self._update(state, cs, engaged, now)
    except Exception:  # a display must not stop the control loop
      self.enabled = False
      if self.plan:
        state.cluster_scene_slots = self.before
      from openpilot.common.swaglog import cloudlog
      cloudlog.exception('cluster icon test')

  def _update(self, state, cs, engaged, now):
    asked = self._request(now)
    if asked is not None:
      reason = self._trouble(cs, engaged) if asked else 'stopped'
      if reason is not None:
        self._end(state, now, reason)
        return
      if not self.plan:
        self.before = getattr(state, 'cluster_scene_slots', None)
      self.plan, self.began = asked, now
    if not self.plan:
      return
    if not isinstance(getattr(state, 'cluster_scene_slots', None), IconCode):
      self.before = getattr(state, 'cluster_scene_slots', None)  # the scene goes on meanwhile
    reason = self._trouble(cs, engaged)
    shows = ONE if len(self.plan) == 1 else SHOWS
    step, into = divmod(now - self.began, shows + PAUSES)
    if reason is None and (step >= len(self.plan) or len(self.plan) == 1 and into >= shows):
      reason = 'done'
    if reason is not None:
      self._end(state, now, reason)
      return
    code = self.plan[int(step)] if into < shows else 0
    state.cluster_scene_slots = IconCode(code)
    self._tell(now, code)

  def _end(self, state, now, reason):
    if self.plan:
      state.cluster_scene_slots = self.before
    self.plan, self.before = (), None
    self._tell(now, 0, reason)
