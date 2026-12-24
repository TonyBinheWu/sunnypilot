"""Keeps deviceState coming when one of the many file and sensor reads around it stalls.

On the road the loop that collects deviceState stood still for 3 to more than 5 seconds, while the rest of the process went on.
selfdrived then reports a communication issue and hands over control, for a message with temperatures and free storage.
"""
import sys
import threading
import time
import traceback

PERIOD = 0.5
STALLED = 1.5 * PERIOD    # s without a new message
MAX_REPEAT = 15.          # s that old values may be repeated. After that the message goes missing and selfdrived reports it


class DeviceStatePublisher:
  def __init__(self, send, to_message, log, clock=time.monotonic):
    self._send, self._to_message, self._log, self._clock = send, to_message, log, clock
    self._lock = threading.Lock()
    self._last = None       # bytes of the last new message
    self._fresh = 0.        # when it was sent
    self._sent = 0.         # when anything was sent
    self._thread_id = None
    self._stalled = False

  def send(self, msg) -> None:
    """From the collecting loop."""
    with self._lock:
      now = self._clock()
      if self._stalled:
        self._log(f"deviceState stall over after {now - self._fresh:.1f} s")
        self._stalled = False
      msg.logMonoTime = int(time.monotonic() * 1e9)  # repeated messages may have gone out since this one was started
      data = msg.to_bytes()
      self._send(data)
      self._last, self._fresh, self._sent, self._thread_id = data, now, now, threading.get_ident()

  def check(self) -> None:
    """From another thread: repeat the last message while the loop is stuck."""
    with self._lock:
      now = self._clock()
      if self._last is None or now - self._sent < (PERIOD if self._stalled else STALLED) or now - self._fresh > MAX_REPEAT:
        return
      if not self._stalled:
        self._stalled = True
        frame = sys._current_frames().get(self._thread_id)
        stack = [f"{f.filename.rsplit('/', 1)[-1]}:{f.lineno} {f.name}" for f in traceback.extract_stack(frame)[-4:]] if frame else []
        self._log(f"deviceState stall at {' > '.join(stack)}")
      msg = self._to_message(self._last)
      msg.logMonoTime = int(time.monotonic() * 1e9)
      self._send(msg.to_bytes())
      self._sent = now

  def run(self, end_event) -> None:
    while not end_event.wait(0.1):
      try:
        self.check()
      except Exception as e:  # must not end hardwared
        self._log(f"deviceState repeat failed: {e!r}")
        end_event.wait(5)
