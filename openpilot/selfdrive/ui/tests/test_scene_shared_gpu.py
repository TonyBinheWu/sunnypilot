import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_shared_gpu as shared


def test_owner_serves_current_exposure_without_a_second_gpu_context(tmp_path, monkeypatch):
  monkeypatch.setattr(shared, 'CHANNEL', tmp_path/'owner'/'request')
  boxes = [dict(kind='motorcycle', score=.8, box=[30, 40, 70, 80])]
  class Net:
    def infer(self, image):
      assert image.shape == shared.SHAPE and np.max(image) == 222
      return boxes
  owner = shared.SharedOwner(Net(), .015)
  frame = SimpleNamespace(image=np.full((384, 640, 3), 222, np.uint8), stamp=time.monotonic())
  def confirm(received, rows, viewport, threshold):
    assert received is frame and rows == boxes and viewport == (640, 384)
    return ['ok']
  cpu = SimpleNamespace(confirm_frame=confirm)
  result = []
  worker = threading.Thread(target=lambda: result.append(shared.request(frame, cpu)))
  worker.start()
  try:
    import select
    assert select.select([owner.sock], [], [], 1)[0]
    assert owner.service(time.monotonic()+.010)
    assert select.select([owner.sock], [], [], 0)[0]
    assert owner.service(time.monotonic()+.05)
    worker.join(1)
    assert result == [['ok']]
  finally:
    owner.close()
    worker.join(1)
  assert shared.request(frame, cpu) is None


def test_drive_request_arriving_during_camera_copy_wins(tmp_path, monkeypatch):
  import select
  monkeypatch.setattr(shared, 'CHANNEL', tmp_path/'owner'/'request')
  owner = shared.SharedOwner(SimpleNamespace(infer=lambda _: pytest.fail('drive was waiting')), .005)
  frame = SimpleNamespace(image=np.zeros(shared.SHAPE, np.uint8), stamp=time.monotonic())
  checked = threading.Event()
  def drive_waiting():
    checked.set()
    return True
  try:
    with ThreadPoolExecutor(max_workers=1) as pool:
      result = pool.submit(shared.request, frame, None)
      assert select.select([owner.sock], [], [], 1)[0]
      assert owner.service(time.monotonic()+.05, driver_pending=drive_waiting)
      assert checked.is_set()
      assert result.result(timeout=1) is None
  finally:
    owner.close()
