"""On-demand native driving frames. Both processes use the same boot's monotonic clock and tmpfs."""
import os
from pathlib import Path
import struct
import time

ROOT = Path('/dev/shm/carrot-driving-screen')
LEASE_NS = 2_500_000_000
MAX_AGE_NS = 1_500_000_000
MAX_BYTES = 512 * 1024


def request_frame(root=ROOT, *, last_frame_id=None):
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
      # The publisher replaces the complete file atomically. Check age and ID
      # against this open inode before allocating the encoded image.
      size = os.fstat(stream.fileno()).st_size - 8
      if not 0 < size <= MAX_BYTES:
        return None
      header = stream.read(8)
      if len(header) != 8:
        return None
      stamp, = struct.unpack('>Q', header)
      if not 0 <= now - stamp < MAX_AGE_NS:
        return None
      if str(stamp) == last_frame_id:
        return stamp, None
      data = stream.read(size)
      if len(data) == size:
        return stamp, data
  except FileNotFoundError:
    return None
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
  with tmp.open('wb') as stream:
    stream.write(struct.pack('>Q', stamp))
    stream.write(jpeg)
  tmp.replace(root/'frame')
  return True
