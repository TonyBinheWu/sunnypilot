"""Low-volume eGPU lifecycle diagnostics for tmux; never the worker protocol."""
import json
import os
import re
import sys
import time


_TRACKER_WARNING = re.compile(
  r"\n[^\n]*/multiprocessing/resource_tracker\.py:\d+: UserWarning: resource_tracker: " +
  r"There appear to be \d+ leaked semaphore objects to clean up at shutdown" +
  r"(?:\r?\n  warnings\.warn\('resource_tracker: There appear to be %d ')?\Z")


def terminal_error_line(error) -> str:
  detail = str(error).rstrip()
  # Boot validation combines stderr and stdout. CPython can append this cleanup
  # warning after the final exception when the failed GPU worker is terminated.
  if warning := _TRACKER_WARNING.search(detail):
    detail = detail[:warning.start()].rstrip()
  return detail.rpartition('\n')[2]


def error_summary(error) -> str:
  return (terminal_error_line(error) or type(error).__name__)[-600:]


def log_event(event: str, **fields) -> None:
  try:
    print('[eGPU] ' + json.dumps({'event': event, 'pid': os.getpid(), 'monotonic_s': round(time.monotonic(), 3), **fields},
                                ensure_ascii=True), file=sys.stderr, flush=True)
  except Exception:
    pass  # A closed diagnostic stream must not change model/fallback behavior.
