"""Publish owner-side allocator and completed inference timing when the local resource view is open."""
from collections import deque
import json
import os
import time
from pathlib import Path

ROOT = Path("/dev/shm")
WATCH = ROOT / "carrot-resource-view"


class GpuWorkload:
  def __init__(self, backend, model, role="primary"):
    self.backend, self.model = backend, str(model)[:128]
    self.start = time.monotonic()
    self.work = 0.
    self.samples = deque(maxlen=64)
    self.guard = None
    self.path = ROOT / f"carrot-gpu-work-{role}.json"

  def completed(self, started, finished):
    elapsed = max(0., finished-started)
    self.samples.append(elapsed*1000)
    self.work += elapsed
    window = finished - self.start
    if window < 1.:
      return
    busy = round(min(100., self.work * 100 / window), 1)
    self.start, self.work = finished, 0.
    try:
      # Snapshot only when the existing local resource view has an active lease.
      if not 0 <= time.time() - WATCH.stat().st_mtime <= 6:
        return
      dev = getattr(getattr(self.backend, "iface", None), "dev_impl", None)
      total = getattr(dev, "vram_size", None)
      allocator = getattr(getattr(dev, "mm", None), "pa_allocator", None)
      free = sum(size for size, _, _, unused in allocator.blocks.values() if unused) if allocator is not None else None
      ms = sorted(self.samples)
      count = len(ms)
      row = dict(worker_samples=count, worker_p50_ms=round(ms[(count-1)//2], 2),
                 worker_p95_ms=round(ms[(count*95-1)//100], 2), worker_max_ms=round(ms[-1], 2),
                 worker_over_50ms=sum(value > 50 for value in ms),
                 pid=os.getpid(), model=self.model, arch=str(self.backend.arch), at=finished,
                 worker_busy=busy, total_bytes=total, free_bytes=free)
      # Already validated by the owner. Observers must never do their own EP0 reads.
      if self.guard is not None and isinstance(self.guard.last, dict) and not self.guard.tripped:
        for key in ('bridge_mv', 'bridge_w', 'ppt_w', 'hotspot_c', 'memory_c', 'smu_avg_w'):
          value = self.guard.last.get(key)
          if type(value) in (int, float):
            row[key] = value
        if callable(peaks := getattr(self.guard, "timing_peaks", None)):
          row.update(peaks())
      tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
      tmp.write_text(json.dumps(row))
      tmp.replace(self.path)
    except (OSError, AttributeError, TypeError, ValueError, RuntimeError, IndexError):
      pass  # Display sampling must never interrupt the producer.
    finally:
      self.samples.clear()
