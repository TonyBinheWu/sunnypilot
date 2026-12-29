"""Subscriptions of loops that look for messages on their own schedule.

msgq signals the thread that made a subscription at every message of it, also when nobody waits for one. A program with
carState, carControl and controlsState is so woken 300 times a second out of its sleep or its other work. A thread that
only makes the subscriptions and ignores the signal takes them instead.

Only for sockets read with a timeout of 0. A reader that waits in poll() needs the signal.
"""
import os
import queue
import signal
import sys
import threading

_lock = threading.Lock()
_maker: tuple[int, queue.SimpleQueue] | None = None


def _make(requests: queue.SimpleQueue) -> None:
  signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGUSR2})
  while True:
    function, args, kwargs, answer = requests.get()
    try:
      answer.put((function(*args, **kwargs), None))
    except BaseException as exc:
      answer.put((None, exc))
    del function, args, kwargs, answer


def quiet(function, *args, **kwargs):
  """function(*args, **kwargs), for example messaging.SubMaster or messaging.sub_sock, made by the thread that ignores the signals."""
  global _maker
  if sys.platform != 'linux':
    return function(*args, **kwargs)
  with _lock:
    if _maker is None or _maker[0] != os.getpid():  # a fork has no threads
      _maker = os.getpid(), queue.SimpleQueue()
      threading.Thread(target=_make, args=(_maker[1],), name='quiet-messaging', daemon=True).start()
    requests = _maker[1]
  answer: queue.SimpleQueue = queue.SimpleQueue()
  requests.put((function, args, kwargs, answer))
  result, error = answer.get()
  if error is not None:
    raise error
  return result
