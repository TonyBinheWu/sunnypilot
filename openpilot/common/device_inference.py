"""Physical C4 Chestnut eligibility. This module also runs inside isolated workers."""
import os
from pathlib import Path
import stat
import tempfile

PROFILE = Path('/data/carrot-chestnut/direct-12v')
# Confirmed nominal socket W -> GPU PPT W. Leave room below the 70% board
# cutoff for the bridge and other loads. The selected lat2v recipe uses 100 W.
DIRECT_PPT = {120: 74, 150: 95, 180: 100}


def is_c4():
  try:
    return Path('/sys/firmware/devicetree/base/model').read_text().strip('\x00').split('comma ')[-1] == 'mici'
  except (OSError, ValueError):
    return False


PHYSICAL = os.path.isfile('/TICI') or os.path.isfile('/AGNOS')
C4 = PHYSICAL and is_c4()
STANDARD_ONLY = PHYSICAL and not C4


def direct_rating():
  """Local device setting only. Never infer a socket rating from the car or a cable."""
  if not C4:
    return None
  try:
    fd = os.open(PROFILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
      meta = os.fstat(fd)
      if not stat.S_ISREG(meta.st_mode) or meta.st_uid not in (0, os.geteuid()) or meta.st_mode & 0o022:
        return None
      data = os.read(fd, 16)
      return next((w for w in DIRECT_PPT if data == f'{w}\n'.encode()), None)
    finally:
      os.close(fd)
  except OSError:
    return None


def suggested_rating(connected):
  # Input text only. Never use the suggested value as a worker power grant.
  return direct_rating() or (180 if C4 and connected else None)


def save_direct_rating(params, watts):
  """Only a local, parked user can confirm or clear a direct-cable profile."""
  from openpilot.selfdrive.alpamayo.carrot import parking_mode, strictly_parked
  if not C4 or type(watts) is not int or (watts != 0 and watts not in DIRECT_PPT):
    raise ValueError('unsupported accessory profile')
  mode = parking_mode(params)
  def parked():
    # A powered session needs fresh Park, standstill, inactive controls and
    # silent/no-output Panda state. A mode change cancels the entire write.
    return (mode is not None and strictly_parked(params, mode) and
            not any(params.get_bool(k) for k in ('UsbGpuActive', 'UsbGpuLoading')))
  if not parked():
    raise ValueError('park before changing the power profile')
  PROFILE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
  f = tempfile.NamedTemporaryFile(dir=PROFILE.parent, delete=False)
  tmp = Path(f.name)
  try:
    with f:
      f.write(f'{watts}\n'.encode())
      f.flush()
      os.fsync(f.fileno())
    if not parked():
      raise ValueError('parking state changed')
    os.replace(tmp, PROFILE)
  finally:
    tmp.unlink(missing_ok=True)
