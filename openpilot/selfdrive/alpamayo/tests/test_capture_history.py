import numpy as np
import pytest

from openpilot.selfdrive.alpamayo.frontend import CAMERAS, Frame, ROLLING_PERIODS_NS, Store, anchor_window, slot_exposures


@pytest.mark.parametrize('period', ROLLING_PERIODS_NS)
def test_rolling_capture_keeps_every_admissible_raw_exposure(period):
  original = Store()
  rolling = Store(rolling_period_ns=period)
  pixels = np.zeros((6, 8), np.uint8)
  pixels.flags.writeable = False
  end = 8_000_000_000
  for i in range(100):
    for camera in CAMERAS:
      if camera == 1 and i % 11 == 0:
        continue  # wide camera gaps must still select the same older exposure
      sof = end - (99 - i)*50_000_000 - (1_000_000 if camera == 1 else 0)
      frame = Frame(camera, i, sof, sof+24_000_000, sof+25_000_000, sof+26_000_000, pixels, 'nv12')
      for store in (original, rolling):
        store.add_frame(frame)
  now = end + 40_000_000
  deadline = anchor_window(period)
  for age in range(0, deadline-40_000_000, 50_000_000):
    args = dict(half_second_slot=end-age, exposures=slot_exposures(period), max_age_ns=deadline)
    before, after = (store.select(now, **args) for store in (original, rolling))
    assert [(f.camera, f.frame_id, f.sof_ns) for f in after.frames] == [(f.camera, f.frame_id, f.sof_ns) for f in before.frames]
    assert after.camera_gaps == before.camera_gaps
  assert rolling.bytes < original.bytes
  if period == 100_000_000:
    assert max(map(len, rolling.frames.values())) <= 20
  # Free-running selection reads the raw two-second history instead of the worker's anchor ring.
  assert len(original.select(now).frames) == 10
