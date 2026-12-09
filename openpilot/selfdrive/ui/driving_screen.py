"""Sample the already composed onroad screen only while a web viewer is present."""
from concurrent.futures import ThreadPoolExecutor
import io
import time

from openpilot.common import driving_screen as frames


def encode_jpeg(width, height, rgba):
  from PIL import Image
  with Image.frombuffer('RGBA', (width, height), rgba, 'raw', 'RGBA', 0, 1) as source, source.convert('RGB') as image, io.BytesIO() as out:
    if image.getbbox() is None:
      return b''
    image.save(out, 'JPEG', quality=82)
    return out.getvalue()


class DrivingScreen:
  def __init__(self, root=frames.ROOT):
    self.root = root
    self.pool = self.job = None
    self.next_check = self.stamp = 0
    self.published = False

  def clear(self):
    self.stamp = 0
    if self.published:
      (self.root/'frame').unlink(missing_ok=True)
      self.published = False

  def update(self, eligible, capture):
    now = time.monotonic_ns()
    try:
      if self.stamp and not eligible():
        self.clear()
      if self.job is not None:
        if not self.job.done():
          return
        job, self.job = self.job, None
        if self.stamp and now - self.stamp < frames.MAX_AGE_NS and frames.wanted(self.root):
          self.published = frames.publish(self.root, self.stamp, job.result())
          if not self.published:
            (self.root/'frame').unlink(missing_ok=True)
      if now < self.next_check:
        return
      self.next_check = now + 400_000_000
      if not frames.wanted(self.root) or not eligible():
        self.clear()
        if self.pool is not None:
          self.pool.shutdown(wait=False)
          self.pool = None
        return
      pixels = capture(864)
      if pixels is None:
        self.clear()
        return
      if self.pool is None:
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='driving-screen')
      self.stamp = now
      self.job = self.pool.submit(encode_jpeg, *pixels)
    except (OSError, ValueError, RuntimeError):
      # Screen sharing is optional. The native UI must continue drawing.
      self.stamp = 0

  def close(self):
    if self.pool:
      self.pool.shutdown(wait=False, cancel_futures=True)
    try:
      self.clear()
    except OSError:
      pass
