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


def test_native_and_cockpit_share_exact_exposure_only(tmp_path, monkeypatch):
  import json
  from openpilot.selfdrive.ui.onroad import scene_objects as scene
  monkeypatch.setattr(scene, 'PACKET', tmp_path/'scene')
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview')
  monkeypatch.setattr(scene, 'camera_clock', lambda: 10.)
  frame = scene.LensFrame('road', 8, 9950000000, 9.95, None, (640, 360), None, (1.5,), 320., None, preview_requested=True)
  packet = scene.combine([(frame, [('car', 15., 1., .5)], {})])
  scene.PACKET.write_text(json.dumps(packet))
  row = dict(frame=8, lens='road', stamp=9.95, eof=9950000000,
             points=[['motorcycle', 10., -1.], ['truck', 15.1, 1.], ['person', 10., -1.], ['car', 70., 0.]])
  preview.PACKET.write_text(json.dumps(row))
  expected = [('car', 15., 1., .5), ('motorcycle', 10., -1., None), ('person', 10., -1., None)]
  assert scene.read_scene(10)[0] == tuple(expected)
  assert scene.cockpit_classifications(10)[0] == expected
  assert len(scene.read_scene(10, positions_only=True)[0]) == 1
  assert len(packet['objects']) == 1
  assert not scene.cockpit_classifications(10.7)[0]
  for delta in (dict(lens='wide'), dict(frame=7), dict(eof=9950000001), dict(stamp=9.)):
    preview.PACKET.write_text(json.dumps(row | delta))
    assert scene.cockpit_classifications(10)[0] == expected[:1]
    assert scene.read_scene(10)[0] == tuple(expected[:1])


def test_projection_requires_ground_and_wide_central_region():
  inverse = np.array([[0., 0., 1.], [.002, 0., -.64], [0., .002, -.36]])
  items = [('person', (.45, .5, .1, .2))]
  geom = ((640, 360), inverse, 320.)
  assert preview.project_observations(items, 'road', (), geom) == []
  assert preview.project_observations(items, 'road', (1.5,), None) == []
  assert preview.project_observations(items, 'wide', (1.5,), geom)[0][1:] == pytest.approx((1.5/.144, 0))
  for b in ((.05, .5, .1, .2), (.4, .1, .1, .2)):
    assert preview.project_observations([('car', b)], 'wide', (1.5,), geom) == []


@pytest.mark.parametrize('widths,expected', [((.10,.105,.111), True), ((.10,.102,.103), False), ((.10,.13,.139), False)])
def test_expansion_rate_and_jitter(widths, expected):
  observer = preview.Expansion()
  for i,w in enumerate(widths):
    result = observer.observe(dict(candidates=[('car', (.5-w/2, .5-w/2, w, w))], frame=i,
                                   eof=i*250000000, lens='road', calibration=(1.4,)))
  assert bool(result) == expected


@pytest.mark.parametrize('usage,cost,main,expected', [(40, 65, .030, True), (55, 65, .030, False),
                                                      (40, 155, .030, False), (40, 65, .033, False)])
def test_acceleration_requires_headroom(monkeypatch, tmp_path, usage, cost, main, expected):
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview')
  monkeypatch.setattr(preview.time, 'monotonic', lambda: 10.)
  monkeypatch.setattr(scene_occupancy, 'camera_clock', lambda: 10.)
  sm = Samples()
  sm['modelV2'].modelExecutionTime = main
  sm['deviceState'].cpuUsagePercent = [usage]*4
  worker = preview.Preview(range(4))
  worker.costs.extend([cost]*3)
  worker.dispatch_at, worker.good = 9.75, 4
  worker.detect = lambda im: []
  frame = NS(frame=8, name='road', stamp=9.95, boot_eof=9950000000, calibration=(), image=np.zeros((4, 4, 3)))
  worker.tick(sm, frame)
  assert bool(worker.submitted) == expected
  if expected:
    worker.future.result(timeout=2)
  worker.close()


def test_warm_worker_rejects_model_slowdown_and_drops_pending_work(tmp_path, monkeypatch):
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview')
  monkeypatch.setattr(preview.time, 'monotonic', lambda: 10.)
  monkeypatch.setattr(scene_occupancy, 'camera_clock', lambda: 10.)
  sm = Samples()
  worker = preview.Preview(range(4))
  worker.costs.extend([50]*3)
  worker.dispatch_at, worker.good = 9.75, 4
  worker.detect = lambda im: []
  frame = NS(frame=8, name='road', stamp=9.95, boot_eof=9950000000, calibration=(), image=np.zeros((4, 4, 3)))
  worker.tick(sm, frame)
  worker.future.result(timeout=2)
  sm['modelV2'].modelExecutionTime = .036
  worker.tick(sm, frame)
  assert not worker.costs and worker.good == 0 and worker.discard
  sm['modelV2'].modelExecutionTime = .030
  worker.tick(sm, frame)
  assert worker.submitted == 1 and worker.published == 0 and not preview.PACKET.exists()
  worker.close()


@pytest.mark.parametrize('c4', [True, False])
@pytest.mark.parametrize('duration', [136, 201])
def test_adaptive_cpu_budget_preserves_guards(monkeypatch, tmp_path, c4, duration):
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview.json')
  monkeypatch.setattr(preview.time, 'monotonic', lambda: 10.)
  monkeypatch.setattr(scene_occupancy, 'camera_clock', lambda: 10.)
  sm = Samples()
  w = preview.Preview(range(4), c4=c4)
  w.future = Future()
  w.dispatch_model_frame = 1
  w.future.set_result(dict(inference_ms=duration, lens='road', candidates=[('car', (.1, .2, .1, .1))],
                           calibration=(1.5,), stamp=9.95, eof=9950000000, frame=2))
  w.tick(sm)
  assert w.reduced == c4
  assert w.published == int(duration <= 200)
  assert w.late_count == int(duration > 200)
  if c4:
    assert w.expansion.previous is None and not w.costs
  if duration > 200:
    assert w.next_at == 15 and not preview.PACKET.exists()


def test_real_preview_session_reuses_both_shapes():
  from openpilot.selfdrive.ui.onroad.scene_yolox import YoloDetector
  detector = YoloDetector(side=(256, 160), threshold=.45, adapt_to_budget=True)
  session = detector.session
  for reduced, count in ((False, 840), (True, 504), (False, 840)):
    detector.set_preview_size(reduced)
    assert detector.session is session and len(detector.grid) == count
    assert detector.detect(np.zeros((362, 640, 3), np.uint8)) == []
    assert session.get_providers() == ['CPUExecutionProvider']


def test_c4_recovers_size_only_after_fast_results_and_headroom(monkeypatch, tmp_path):
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview.json')
  monkeypatch.setattr(preview.time, 'monotonic', lambda: 10.)
  monkeypatch.setattr(scene_occupancy, 'camera_clock', lambda: 10.)
  sm = Samples()
  w = preview.Preview(range(4), c4=True)
  w.select_size(True)
  w.detect = lambda image: []
  w.good, w.dispatch_at, w.fast_streak = 4, 9., 3
  frame = NS(frame=8, name='wide', stamp=9.95, boot_eof=9950000000, calibration=(), image=np.zeros((4, 4, 3)))
  sm['deviceState'].cpuUsagePercent = [70]*4
  w.tick(sm, frame)
  assert w.reduced and not w.submitted
  sm['deviceState'].cpuUsagePercent = [55]*4
  w.tick(sm, frame)
  assert w.reduced and w.reduced_count == w.submitted == 1
  w.future.result(timeout=2)
  w.tick(sm)
  w.fast_streak, w.dispatch_at = 3, 9.
  sm['deviceState'].cpuUsagePercent = [40]*4
  w.tick(sm, frame)
  assert not w.reduced and w.reduced_count == 1 and w.submitted == 2
  w.future.result(timeout=2)
  w.close()


@pytest.mark.parametrize('c4,usage,main,last,age,elapsed,expected', [
  (True, 68, .026, 100, .8, .8, True),
  (False, 68, .026, 100, .8, .8, False),
  (True, 69, .026, 100, .8, .8, False),
  (True, 68, .028, 100, .8, .8, False),
  (True, 68, .026, 140, .8, .8, False),
  (True, 68, .026, 100, 2.1, 2.2, False),
  (True, 68, .026, 100, .4, .6, False),
])
def test_c4_warm_light_tier(monkeypatch, tmp_path, c4, usage, main, last, age, elapsed, expected):
  from concurrent.futures import ThreadPoolExecutor
  monkeypatch.setattr(preview, 'PACKET', tmp_path/'preview.json')
  monkeypatch.setattr(preview.time, 'monotonic', lambda: 10.)
  monkeypatch.setattr(scene_occupancy, 'camera_clock', lambda: 10.)
  sm = Samples()
  sm['deviceState'].cpuUsagePercent = [usage]*4
  sm['modelV2'].modelExecutionTime = main
  w = preview.Preview(range(4), c4=c4)
  w.detect = lambda im: []
  w.good, w.last_ms, w.dispatch_at = 12, last, 10.-elapsed
  frame = NS(frame=8, name='road', stamp=9.95, boot_eof=9950000000, calibration=(), image=np.zeros((4, 4, 3)))
  w.tick(sm, frame)
  assert w.pool is None
  w.pool = ThreadPoolExecutor(max_workers=1)
  w.recent.append(10.-age)
  w.overruns = 1
  w.tick(sm, frame)
  assert w.submitted == 0
  w.overruns = 0
  w.tick(sm, frame)
  assert bool(w.light_count) == bool(w.submitted) == expected
  if expected:
    assert w.interval == .75 and w.reduced
    w.future.result(timeout=2)
  w.close()
