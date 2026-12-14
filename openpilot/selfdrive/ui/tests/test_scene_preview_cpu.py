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


@pytest.mark.parametrize("field,change", [
  ("lens", "wide"), ("frame", 2), ("eof", 1_500_000_000), ("eof", 2_200_000_000),
  ("calibration", (.1,)), ("calibration", ()), ("ambiguous", True), ("kind", "person"), ("width", .09),
])
def test_approach_only_for_unambiguous_fresh_growth(field, change):
  from openpilot.selfdrive.ui.onroad.scene_approach import Expansion, candidates

  def run(mod):
    observer = Expansion()
    for i in range(3):
      delta = mod if i == 2 else {}
      w = delta.get("width", .10 + .02*i)
      box = (.5-w/2, .5-w/2, w, w)
      items = candidates([(delta.get("kind", "motorcycle"), box)] * (2 if delta.get("ambiguous") else 1))
      result = observer.observe(dict(lens=delta.get("lens", "road"), frame=delta.get("frame", i+1),
                                     eof=delta.get("eof", 1_000_000_000 + i*500_000_000),
                                     calibration=delta.get("calibration", (0.,)), candidates=items))
      if i < 2:
        assert not result
    return result

  assert run({}) == ["motorcycle"]
  assert not run({field: change})


@pytest.mark.parametrize("field,value", [("visionCompute", "nonUsb"), ("actionModelSource", "internal")])
def test_cpu_preview_releases_on_split_source(monkeypatch, tmp_path, field, value):
  monkeypatch.setattr(preview, "PACKET", tmp_path/"preview.json")
  monkeypatch.setattr(preview.time, "monotonic", lambda: 10.)
  sm = Samples()
  worker = preview.Preview(range(4))
  worker.pool = NS(shutdown=lambda **_: None)
  preview.PACKET.write_text("{}")
  setattr(sm["modelV2"], field, value)
  worker.tick(sm)
  assert worker.pool is None and not preview.PACKET.exists()
  assert not worker.disabled and worker.submitted == 0


def test_shadow_ignores_invalid_or_clipped_boxes():
  from openpilot.selfdrive.ui.onroad.scene_approach import candidates
  assert not candidates([("person", (0., .1, .2, .3)), ("car", (.1, .2, float("nan"), .2))])


def test_followup_slots_and_shadow_packet(monkeypatch, tmp_path):
  import json
  sm = Samples()
  worker = preview.Preview(range(4))
  monkeypatch.setattr(preview, "PACKET", tmp_path/"preview.json")
  monkeypatch.setattr(preview.time, "monotonic", lambda: clock)
  monkeypatch.setattr(scene_occupancy, "camera_clock", lambda: clock)
  widths = iter((.10, .12, .14))
  def detect(image):
    width = next(widths)
    return [("motorcycle", (.4, .4, width, width))]
  worker.detect = detect
  clock = 10.
  for i in range(2):
    sm["modelV2"].frameId = i
    worker.tick(sm)
  for i in range(3):
    clock = 10. + i*.5
    sm.logMonoTime = dict.fromkeys(sm, int(clock * 1e9))
    sm["modelV2"].frameId = 3+i
    frame = NS(frame=i+1, name="road", stamp=clock, boot_eof=int(clock*1e9),
               calibration=(0.,), image=np.zeros((4, 4, 3)))
    worker.tick(sm, frame)
    worker.future.result(timeout=2)
    worker.tick(sm, frame)
    row = json.loads(preview.PACKET.read_text())
    assert row["model_frame_at_dispatch"] == 3+i
    assert row["expanding_shadow"] == (["motorcycle"] if i == 2 else [])
    assert "candidates" not in row
    assert worker.submitted == i+1
  assert worker.lens == "wide"
  worker.close()
