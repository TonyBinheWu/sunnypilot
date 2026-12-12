"""Replay-only two-worker inference with one immutable camera pair in flight."""
import time

from openpilot.selfdrive.modeld.camera_sync import MAX_CAMERA_SKEW_NS
from openpilot.selfdrive.modeld.sunny_runner import EXTERNAL_TIMEOUT, Sender

PERIOD_NS = 50_000_000
TIMEOUT_NS = round(EXTERNAL_TIMEOUT * 1e9)
RETURN_RESERVE_NS = 2_000_000
READY_STREAK = 8


class PairedSunny:
  """Both independent recurrent models must consume every frame, even during prepare_only."""
  def __init__(self, local, external, *, clock=time.monotonic_ns, sender=Sender):
    if (local.usbgpu or not external.usbgpu or local.image_owner is not external or
        set(local.views) != set(external.views)):
      raise ValueError('incompatible paired workers')
    self.local, self.external, self.clock = local, external, clock
    self.ltx, self.etx = sender(local), sender(external)
    self.previous = self.selected_at = self.fault = None
    self.ready_streak = 0
    self.pending = None
    self.winner = None
    self.retired = False

  def _retire_external(self):
    if not self.retired:
      self.retired = True
      self.pending = None
      self.etx.close()
      self.external.close()

  def close(self):
    self._retire_external()
    self.ltx.close()

  def _validate(self, model, reply, token, start, deadline):
    external = model is self.external
    if (type(reply) is not tuple or len(reply) != (3 if external else 2) or reply[0] != token or
        type(reply[1]) is not dict or 'plan' not in reply[1]):
      raise ValueError('missing or mismatched paired response')
    if external and (type(reply[2]) is not int or not start <= reply[2] <= min(deadline, self.clock())):
      raise TimeoutError('invalid or late completion timestamp')
    return reply[1]

  def _drain_pending(self):
    # A soft miss has already used local output. Before reusing the mapping,
    # require proof that the previous external inference finished on time.
    # Its plan can never be selected, even if the next camera frame is late.
    if self.pending is not None:
      token, start, deadline = self.pending
      self.pending = None
      try:
        self._validate(self.external, self.external.receive(0.), token, start, deadline)
      except Exception as exc:
        self.fault = type(exc).__name__
        self._retire_external()

  def _get(self, model, token, deadline):
    remaining = deadline - self.clock()
    if remaining < 0:
      raise TimeoutError('expired paired budget')
    reply = model.receive(remaining / 1e9)
    if self.clock() > deadline:
      raise TimeoutError('late paired response')
    return self._validate(model, reply, token, self.started_at, deadline)

  def _choose_external(self, token, deadline):
    # Never wait for a fresh 25 ms window when a consistently earlier GPU
    # misses the current publication slot and the local result is ready.
    try:
      reply = self.external.receive(0.)
    except TimeoutError:
      if self.clock() >= deadline:
        raise
    else:
      immediate = self._validate(self.external, reply, token, self.started_at, deadline)
      self.ready_streak = min(READY_STREAK, self.ready_streak + 1)
      # A slow local completion can consume the final return reserve even
      # though the parent already received a timely GPU result. Drop that
      # plan, but the validated histories are still aligned for the next pair.
      return immediate if self.clock() <= deadline else None
    if self.ready_streak == READY_STREAK and self.selected_at is not None:
      # Early exposure pairs need the same protection as late pairs. An OS
      # timed wait for even a few ms may wake past the older camera's expiry.
      self.pending = token, self.started_at, deadline
      self.ready_streak = 0
      return None
    self.ready_streak = 0
    return self._get(self.external, token, deadline)

  def run(self, main, wide, bufs, transforms, inputs, prepare_only, *, veto=None):
    if self.retired:
      raise RuntimeError('paired inference retired')
    token = (main.frame_id, main.timestamp_eof, wide.frame_id, wide.timestamp_eof)
    self.winner = None
    start = self.started_at = self.clock()
    try:
      if (not all(type(x) is int and x >= 0 for x in token) or
          not 0 < main.timestamp_sof <= token[1] <= start or not 0 < wide.timestamp_sof <= token[3] <= start or
          abs(main.timestamp_sof - wide.timestamp_sof) > MAX_CAMERA_SKEW_NS or
          start - min(token[1], token[3]) >= PERIOD_NS or
          (self.previous is not None and any(a <= b for a, b in zip(token, self.previous, strict=True)))):
        raise ValueError('invalid, stale or duplicate camera pair')
      expires = min(token[1], token[3]) + PERIOD_NS
      deadline = min(start + TIMEOUT_NS, expires - RETURN_RESERVE_NS)
      if self.selected_at is not None and not prepare_only:
        # Earlier-than-target completions must not shorten every subsequent
        # budget (even a 1 us jitter could otherwise retire a healthy GPU).
        deadline = min(deadline, max(start + 25_000_000, self.selected_at + PERIOD_NS))
      self._drain_pending()
      self.local.stage(bufs)
      request = ('paired', token, transforms, inputs)
      self.ltx.requests.put_nowait(request)
      if not self.retired:
        try:
          if veto is not None:
            veto()
          if self.clock() >= deadline:
            raise TimeoutError('no external budget left')
          self.etx.requests.put_nowait(request)
        except Exception as exc:
          self.fault = type(exc).__name__
          self._retire_external()
      # A hot standby that could not follow the same inputs must never be reused.
      fallback = self._get(self.local, token, min(start + TIMEOUT_NS, expires))
      result = None
      if not self.retired:
        try:
          result = self._choose_external(token, deadline)
        except Exception as exc:
          self.fault = type(exc).__name__
          self._retire_external()
      if self.retired:
        # Do not cancel an outstanding local send on a pre-dispatch veto.
        self.ltx.close()
      self.winner = self.external if result is not None else self.local
      if result is None:
        result = fallback
      self.previous = token
      if prepare_only:
        self.selected_at = None
        return None
      self.selected_at = self.clock()
      if self.selected_at >= expires:
        raise TimeoutError('missed source frame')
      return result
    except BaseException:
      self.close()
      self.local.close()
      raise
