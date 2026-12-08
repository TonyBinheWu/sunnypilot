import threading
import time
from types import SimpleNamespace

import numpy as np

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
