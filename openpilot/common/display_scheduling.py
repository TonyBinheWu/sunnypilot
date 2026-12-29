"""Low-priority display placement, including workers and CPU hotplug transitions."""
import os
import sys
import time
from pathlib import Path

LITTLE_CORES = {0, 1, 2, 3}
DISPLAY_NICE = 19


def core_online(core: int) -> bool:
  try:
    return Path(f'/sys/devices/system/cpu/cpu{core}/online').read_text().strip() == '1'
  except OSError:
    return False


def thread_ids(pid: int | str = 'self') -> list[int]:
  try:
    return [int(p.name) for p in Path(f'/proc/{pid}/task').iterdir()]
  except FileNotFoundError:
    return []  # Encoder exited before its worker sweep.


def core_times(core: int) -> tuple[int, int] | None:
  """Busy and total clock ticks of one core."""
  try:
    for line in Path('/proc/stat').read_text().splitlines():
      if line.startswith(f'cpu{core} '):
        ticks = [int(v) for v in line.split()[1:9]]
        return sum(ticks) - ticks[3] - ticks[4], sum(ticks)
  except (OSError, ValueError):
    pass
  return None


def waited_ns() -> int | None:
  """How long the main thread was ready to run but had no core."""
  try:
    return int(Path('/proc/self/schedstat').read_text().split()[1])
  except (OSError, ValueError, IndexError):
    return None


class C4UiPlacement:
  """Move the C4's screen to core 7 while core 6 leaves it waiting.

  Cores 6 and 7 are isolated (isolcpus): the kernel does not balance between them, so a wider affinity mask changes
  nothing. Core 6 also runs controlsd, selfdrived and camerad, and the screen waited there 49-68% of the time. The
  driving model on core 7 is realtime and takes the core whenever it wants. The move is undone when the screen does not
  wait clearly less, when the model gets slower or when it drops a frame, and is then tried again later and later.
  """
  HOME, SPARE = 6, 7
  WINDOW = 5.0
  MIN_WAIT = 0.25
  MAX_SPARE_BUSY = 0.60
  MODEL_MARGIN = 0.0015
  RETRY = 60.0

  def __init__(self, times=core_times, waited=waited_ns, log=None):
    self.times, self.waited, self.log = times, waited, log
    self.failures = 0
    self.reset()

  def reset(self) -> None:
    self.core = self.HOME
    self.retry_at = 0.0
    self.failures = 0
    self.start(None)

  def start(self, now: float | None, settle: bool = False) -> None:
    self.since, self.settle = now, settle
    self.model_sum, self.model_count = 0.0, 0
    if now is not None:
      self.first_wait, self.first_times = self.waited(), self.times(self.SPARE)

  def go(self, core: int, now: float, reason: str, **data) -> None:
    self.core = core
    if core == self.HOME:
      self.failures += 1
      self.retry_at = now + self.RETRY * 2 ** min(self.failures - 1, 5)
    if self.log is not None:
      self.log('uiCorePlacement', core=core, reason=reason, failures=self.failures, **data)
    self.start(now, settle=True)

  def update(self, now: float, onroad: bool, model_time: float | None, dropped: bool) -> int:
    """model_time: execution time of a new model frame, or None. dropped: the model is late, skipped a frame or is gone."""
    if not onroad:
      if self.since is not None or self.core != self.HOME:
        self.reset()
      return self.core
    if self.since is None:
      self.start(now, settle=True)
      return self.core
    if self.core == self.SPARE and dropped:
      self.go(self.HOME, now, 'model')
      return self.core
    if model_time is not None:
      self.model_sum += model_time
      self.model_count += 1
    elapsed = now - self.since
    if elapsed < self.WINDOW:
      return self.core
    if self.settle:  # the first window after a start or a move does not count
      self.start(now)
      return self.core

    wait, times = self.waited(), self.times(self.SPARE)
    if None in (wait, times, self.first_wait, self.first_times) or times[1] <= self.first_times[1] or not self.model_count:
      if self.core == self.SPARE:
        self.go(self.HOME, now, 'unknown')
      else:
        self.start(now)
      return self.core
    waiting = (wait - self.first_wait) / 1e9 / elapsed
    busy = (times[0] - self.first_times[0]) / (times[1] - self.first_times[1])
    model = self.model_sum / self.model_count
    data = {'waiting': round(waiting, 3), 'spare_busy': round(busy, 3), 'model_ms': round(model * 1000, 2)}
    if self.core == self.HOME:
      if now >= self.retry_at and waiting > self.MIN_WAIT and busy < self.MAX_SPARE_BUSY and not dropped:
        self.before = waiting, model
        self.go(self.SPARE, now, 'waiting', **data)
        return self.core
    elif model > self.before[1] + self.MODEL_MARGIN:
      self.go(self.HOME, now, 'model_slower', **data)
      return self.core
    elif waiting > self.before[0] * 0.8:
      self.go(self.HOME, now, 'no_gain', **data)
      return self.core
    self.start(now)
    return self.core


class DisplayScheduler:
  def __init__(self, onroad_core: int, *, enabled: bool, include_little: bool = False,
               extra_onroad_cores: tuple[int, ...] = ()):
    self.core = onroad_core
    self.include_little = include_little
    self.extra_onroad_cores = extra_onroad_cores
    self.enabled = enabled and sys.platform == 'linux'
    self.onroad = None
    self.next_check = 0.0

  def update(self, onroad: bool, *, force: bool = False, child_pid: int | None = None) -> None:
    if not self.enabled:
      return
    now = time.monotonic()
    if not force and onroad == self.onroad and now < self.next_check:
      return
    self.onroad = onroad
    self.next_check = now + 0.5
    big_cores = {core for core in (self.core, *self.extra_onroad_cores) if onroad and core_online(core)}
    cores = big_cores or LITTLE_CORES
    if onroad and self.include_little:
      cores = cores | LITTLE_CORES
    low_priority = bool(big_cores) or (onroad and self.include_little)
    nice = DISPLAY_NICE if low_priority else 0
    workers = thread_ids()
    if child_pid is not None:
      workers.extend(thread_ids(child_pid))
    for tid in workers:
      try:
        # Lower display priority before moving onto camera/model CPUs. New
        # workers inherit this policy and are checked on the next sweep.
        if os.sched_getscheduler(tid) != os.SCHED_OTHER:
          os.sched_setscheduler(tid, os.SCHED_OTHER, os.sched_param(0))
        if low_priority and os.getpriority(os.PRIO_PROCESS, tid) != nice:
          os.setpriority(os.PRIO_PROCESS, tid, nice)
        if os.sched_getaffinity(tid) != cores:
          try:
            os.sched_setaffinity(tid, cores)
          except OSError:
            # A power-save transition can offline the target after the check.
            os.sched_setaffinity(tid, LITTLE_CORES)
        if not low_priority and os.getpriority(os.PRIO_PROCESS, tid) != nice:
          try:
            os.setpriority(os.PRIO_PROCESS, tid, nice)
          except PermissionError:
            # Older service limits may prohibit raising nice again. Retaining
            # low priority is safe; never leave the worker pinned to an offline CPU.
            pass
      except ProcessLookupError:
        pass  # Worker exited during enumeration.
