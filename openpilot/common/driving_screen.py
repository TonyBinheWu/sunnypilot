"""On-demand native driving frames. Both processes use the same boot's monotonic clock and tmpfs."""
import os
from pathlib import Path
import struct
import time

ROOT = Path('/dev/shm/carrot-driving-screen')
LEASE_NS = 2_500_000_000
MAX_AGE_NS = 1_500_000_000
MAX_BYTES = 512 * 1024


def request_frame(root=ROOT):
  root.mkdir(mode=0o700, exist_ok=True)
  lease = root/'viewer'
  now = time.monotonic_ns()
  try:
    os.utime(lease, ns=(now, now))
  except FileNotFoundError:
    lease.touch(mode=0o600, exist_ok=True)
    os.utime(lease, ns=(now, now))
  try:
    with (root/'frame').open('rb') as stream:
      data = stream.read(8 + MAX_BYTES + 1)
  except FileNotFoundError:
    return None
  if not 8 < len(data) <= 8 + MAX_BYTES:
    return None
  stamp, = struct.unpack_from('>Q', data)
  if 0 <= now - stamp < MAX_AGE_NS:
    return stamp, data[8:]
  return None


def wanted(root=ROOT):
  try:
    return 0 <= time.monotonic_ns() - (root/'viewer').stat().st_mtime_ns < LEASE_NS
  except OSError:
    return False


def publish(root, stamp, jpeg):
  if not jpeg or len(jpeg) > MAX_BYTES:
    return False
  tmp = root/'frame.tmp'
  tmp.write_bytes(struct.pack('>Q', stamp) + jpeg)
  tmp.replace(root/'frame')
  return True
