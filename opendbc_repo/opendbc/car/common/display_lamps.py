import time


def fresh_lamp_signals(cp, address: int, size: int, *signals: str, now_ns: int | None = None) -> bool:
  """Check that all requested bits came from a recent accepted OEM lamp frame."""
  stamps = cp.ts_nanos.get(address, {})
  if not stamps or len(cp.dat.get(address, b"")) != size or cp.bus_timeout:
    return False
  # Original Panda CAN events are timestamped with CLOCK_BOOTTIME, including
  # suspend. Checking the clock as well as the parser's watermark expires a
  # previously illuminated lamp even if no CAN packets arrive on any bus.
  if now_ns is None:
    now_ns = time.clock_gettime_ns(time.CLOCK_BOOTTIME) if hasattr(time, "CLOCK_BOOTTIME") else time.monotonic_ns()
  watermark = cp._last_update_nanos
  if watermark > now_ns:
    return False
  values = cp.vl.get(address, {})
  for name in signals:
    stamp = stamps.get(name, 0)
    if stamp <= 0 or not now_ns - 500_000_000 < stamp <= watermark or values.get(name) not in (0, 1):
      return False
  return True


def brake_lamp_state(cp, address: int, size: int, signal: str, *, now_ns: int | None = None) -> str:
  if not fresh_lamp_signals(cp, address, size, signal, now_ns=now_ns):
    return "unknown"
  return "on" if cp.vl[address][signal] == 1 else "off"
