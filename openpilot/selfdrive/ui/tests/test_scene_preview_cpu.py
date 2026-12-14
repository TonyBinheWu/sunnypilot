from concurrent.futures import Future
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_occupancy, scene_yolo_preview as preview


class Samples(dict):
  def __init__(self):
    super().__init__(modelV2=NS(visionCompute='usbGpu', actionModelSource='usbGpu', frameId=1,
                              modelExecutionTime=.030, frameDropPerc=0),
                     carState=NS(canValid=True, canTimeout=False),
                     deviceState=NS(started=True, thermalStatus='green', memoryUsagePercent=72, cpuUsagePercent=[40]*4))
    self.valid = dict.fromkeys(self, True)
    self.alive = dict.fromkeys(self, True)
    self.logMonoTime = dict.fromkeys(self, 10_000_000_000)


@pytest.mark.parametrize('service,key,value', [
  ('modelV2', 'visionCompute', 'nonUsb'), ('modelV2', 'actionModelSource', 'internal'),
  ('modelV2', 'modelExecutionTime', .036), ('modelV2', 'modelExecutionTime', float('nan')),
  ('modelV2', 'frameDropPerc', .01), ('deviceState', 'cpuUsagePercent', [80]*4),
  ('deviceState', 'thermalStatus', 'yellow'), ('deviceState', 'memoryUsagePercent', 85),
  ('carState', 'canValid', False), ('carState', 'canTimeout', True)])
def test_preview_sheds_load(service, key, value):
  sm = Samples()
  assert preview.available(sm, (0, 1, 2, 3), 10)
  assert not preview.available(sm, (0, 1, 2, 3), 10.2)
  setattr(sm[service], key, value)
  assert not preview.available(sm, (0, 1, 2, 3), 10)


def test_preview_single_flight_and_expiry(monkeypatch, tmp_path):
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview.json')
  monkeypatch.setattr(preview.time, 'monotonic', lambda: 10.)
  monkeypatch.setattr(scene_occupancy, 'camera_clock', lambda: 10.)
  worker = preview.Preview(range(4))
  sm = Samples()
  frame = NS(frame=8, name='road', stamp=9.95, boot_eof=9950000000, calibration=(), image=np.zeros((4, 4, 3)))
  worker.detect = lambda im: [('person', (0., 0., .4, .5)), ('person', (0., 0., .4, .5))]
  for i in range(2):
    sm['modelV2'].frameId = i
    worker.tick(sm, frame)
    assert worker.pool is None
  sm['modelV2'].frameId = 3
  worker.tick(sm, frame)
  result = worker.future.result(timeout=2)
  worker.tick(sm)
  assert preview.read_preview(10, 10) == ('person',)
  assert preview.read_preview(10.7, 10) is None
  assert preview.read_preview(10, 10.7) is None
  for count in range(1, 4):
    worker.future = Future()
    worker.future.set_result(dict(result, inference_ms=201))
    worker.tick(sm)
    assert worker.overruns == count and worker.next_at == 10 + 5*count
    assert worker.published == 1
    assert worker.disabled == (count == 3)
  assert worker.pool is None
