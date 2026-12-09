"""Raw Qualcomm cDSP sleep counters sampled alongside on-road logs."""
from pathlib import Path
import time


MASTER_STATS = Path("/sys/power/rpmh_stats/master_stats")
FIELDS = {"Sleep Count": "sleep_count", "Sleep Last Entered At": "last_entered_ticks",
          "Sleep Last Exited At": "last_exited_ticks", "Sleep Accumulated Duration": "accumulated_sleep_ticks"}


def read_cdsp_sleep(path=MASTER_STATS):
  try:
    with path.open(encoding="ascii") as f:
      start = time.monotonic_ns()
      data = f.read(4097)
      end = time.monotonic_ns()
    if len(data) > 4096:
      return None
    for block in data.strip().split("\n\n"):
      lines = block.splitlines()
      if not lines or lines[0].strip() != "CDSP":
        continue
      fields = dict(line.strip().split(":", 1) for line in lines[1:])
      if int(fields["Version"], 0) != 1:
        return None
      counters = {key: int(fields[label], 0) for label, key in FIELDS.items()}
      if any(not 0 <= v < 1 << 64 for v in counters.values()):
        return None
      return {"mono_time_ns": (start + end) // 2, **counters}
  except (OSError, ValueError, KeyError):
    pass
  return None


def log_cdsp_sleep(params, emit):
  try:
    if params.get_bool("IsOnroad"):
      sample = read_cdsp_sleep()
      if sample is not None:
        emit("cdspSleepResidency", **sample)
  except Exception:
    pass  # Optional diagnostics must not interrupt hardware state updates.
