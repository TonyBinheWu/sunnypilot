"""Offline arbitration experiment. These records contain timestamps, never driving commands."""
from dataclasses import dataclass

from openpilot.selfdrive.modeld.sunny_runner import EXTERNAL_TIMEOUT


@dataclass(frozen=True)
class Completion:
  frame: int
  eof_ns: int
  done_ns: int
  valid: bool = True
  history_ready: bool = True


def select(frame, eof_ns, local, external, *, fault_ns=None):
  """Compare concurrently computed candidates with the same source time and frame."""
  def matches(value):
    return (isinstance(value, Completion) and value.frame == frame and value.eof_ns == eof_ns
            and value.valid is True and value.history_ready is True and value.done_ns >= eof_ns)

  deadline = eof_ns + round(EXTERNAL_TIMEOUT * 1e9)
  if fault_ns is None and matches(external) and external.done_ns <= deadline:
    return 'usbGpu', external.done_ns
  if not matches(local):
    return None
  # No instantaneous knowledge of timeouts. The watchdog must actually expire
  # or a transport/power failure must already have been observed.
  detected = deadline if fault_ns is None else min(deadline, max(eof_ns, fault_ns))
  ready = max(local.done_ns, detected)
  return ('internal', ready) if ready < eof_ns + 50_000_000 else None
