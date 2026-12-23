import ast
import json
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_objects as objects, scene_occupancy as occupancy


def sample(lens, stamp):
  return NS(name=lens, stamp=stamp, boot_eof=round(stamp*1e9), frame=1)


def test_shared_exposure_prefers_road_and_preserves_wide_heading_outside_overlap():
  road = (sample('road', 4), [('car', 12., 0., 1.57)], {'motorcycle': 1})
  wide = (sample('wide', 4.025), [('car', 12.2, .4, None), ('person', 4., -3., -1.57)], {'motorcycle': 1})
  data = objects.combine([wide, road])
  assert data['objects'] == [('car', 12., 0., 1.57), ('person', 4., -3., -1.57)]
  assert data['eof'] == 4_000_000_000 and data['sources'] == {'road': [1, 4_000_000_000], 'wide': [1, 4_025_000_000]}
  assert data['unplaced'] == {'motorcycle': 1}
  assert data['lensCounts'] == {'road': {'placed': 1, 'imageOnly': 1}, 'wide': {'placed': 2, 'imageOnly': 1}}
  wide[0].boot_eof += 90_000_000
  assert objects.combine([wide, road])['objects'] == wide[1]
  assert set(objects.combine([wide, road])['lensCounts']) == {'wide'}


def test_boot_clock_and_stale_source_expire_even_across_suspend(tmp_path, monkeypatch):
  packet = tmp_path/'objects'
  monkeypatch.setattr(objects, 'PACKET', packet)
  data = objects.combine([(sample('road', 10), [('truck', 10, 0, None)], {})])
  packet.write_text(json.dumps(data))
  monkeypatch.setattr(objects, 'camera_clock', lambda: 10.1)
  assert objects.read_scene(10.1)[0] == (('truck', 10, 0, None),)
  monkeypatch.setattr(objects, 'camera_clock', lambda: 14)
  assert objects.read_scene(10.2) == ((), (), ())


def test_intermediate_single_lens_does_not_blink_out_a_fresh_complete_pair(tmp_path, monkeypatch):
  packet = tmp_path/'objects'
  monkeypatch.setattr(objects, 'PACKET', packet)
  road = (sample('road', 5.), [('car', 15., 1., 1.57)], {})
  wide = (sample('wide', 5.01), [('person', 4., -1., -1.57)], {})
  newest = objects.combine([(sample('road', 5.5), [('car', 15., 2., 1.57)], {})])
  newest['previousPair'] = objects.combine([road, wide])
  packet.write_text(json.dumps(newest))
  now = [5.55]
  monkeypatch.setattr(objects, 'camera_clock', lambda: now[0])
  assert len(objects.read_scene(now[0])[0]) == 2
  now[0] = 5.7
  assert objects.read_scene(now[0])[0] == (('car', 15., 2., 1.57),)
  now[0] = 6.2
  assert objects.read_scene(now[0])[0] == ()


def test_fisheye_periphery_and_clipped_boxes_only_count_as_image_evidence():
  lens = objects.Lens('wide', None)
  det = NS(detect=lambda _: [('truck', (.78, .48, .15, .22)), ('person', (-.03, .5, .15, .18))])
  frame = objects.LensFrame('wide', 0, 1, 1., None, (1344, 760), np.eye(3), (0, 0, 0, 0, 0, 0, 1.2), 425., None)
  tracks, unplaced = lens.classify(frame, det)
  assert tracks == [] and unplaced == {'truck': 1, 'person': 1}


def test_occupancy_requires_supported_raised_surface_and_real_optical_crop():
  width, height, fx = 1344, 760, 1141.5
  roi = occupancy.optical_crop(width, height, fx)
  assert roi and all(item % 2 == 0 for item in roi)
  camera = np.array([[fx,0,width/2], [0,fx,height/2], [0,0,1.]])
  view = np.array([[0,1,0],[0,0,1],[1,0,0]])
  inverse = np.linalg.inv(camera @ view)
  hits = np.zeros((1,43,36,64), np.float32)
  free = np.ones_like(hits)
  hits[0,10,17,31] = .4
  hits[0,10,17,32] = .18
  cells = occupancy.elevated_cells(hits, free, inverse, 1.4, roi)
  assert cells == [[12.5, -.5, 1.]]
  assert occupancy.optical_crop(320, 100, 1000) is None
  assert occupancy.elevated_cells(hits*.1, free, inverse, 1.4, roi) == []
  with pytest.raises(ValueError):
    occupancy.elevated_cells(hits, free[0], inverse, 1.4, roi)


def test_occupancy_uses_actual_capture_timestamp_and_clears_on_calibration_change(tmp_path, monkeypatch):
  output = tmp_path/'scene'
  monkeypatch.setattr(occupancy,'PACKET',output)
  now = [1.]
  monkeypatch.setattr(occupancy,'camera_clock', lambda: now[0])
  monkeypatch.setattr(occupancy.time,'monotonic', lambda: now[0])
  occ = occupancy.SceneOccupancy()
  occ.enabled = True
  occ.last_calibration = np.zeros(10)
  hits = np.zeros((1,43,36,64), np.float32)
  hits[0,10,17,32] = .5
  def infer(outputs, inputs):
    assert outputs == ['occupied','visible_free']
    assert inputs['rgb'].shape == (1,3,126,224)
    return hits, hits*0+1.
  occ.session = NS(run=infer)
  image = np.zeros((126,224,3),np.uint8)
  inverse = np.array([[0,0,1.],[.003,0,-.5],[0,.003,-.3]])
  assert occ.infer(image,inverse,1.4,(0,0,320,200),1.,10**9,0)
  assert occupancy.read_cells(1.)
  now[0] = 3.
  assert not occupancy.read_cells(1.) and not occ.infer(image,inverse,1.4,(0,0,320,200),1.,10**9,0)
  occ.invalidate()
  assert not output.exists()
  assert not occ.infer(image,inverse,1.4,(0,0,320,200),3.,3*10**9,0)


@pytest.mark.parametrize('started,view,loading,lat2v,expected', [
  (True,0,False,True,True), (True,2,False,True,True), (True,1,False,False,False), (False,0,True,True,False),
  (True,2,True,True,False), (True,2,True,False,True),
])
@pytest.mark.parametrize('device', ['tizi', 'mici', 'tici', 'pc'])
def test_manager_starts_actual_dynamic_3d_mode(started, view, loading, lat2v, expected, device):
  # Isolate the production manager predicate from hardware/IPC startup.
  source = Path(__file__).parents[3]/'system/manager/process_config.py'
  tree = ast.parse(source.read_text(encoding='utf-8'))
  tree.body = [ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0),
               *(n for n in tree.body if getattr(n,'name','') in ('driving_scene_objects', 'scene_shown'))]
  ns = {'lat2v_enabled': lambda *_: lat2v, 'HARDWARE': NS(get_device_type=lambda: device)}
  exec(compile(ast.fix_missing_locations(tree), str(source), 'exec'), ns)
  assert ns['driving_scene_objects'](started, NS(get=lambda key, return_default: view, get_bool=lambda key: loading), None) is (expected and device in ('tizi', 'mici'))


def test_cockpit_uses_same_located_classes_as_c4_and_expires_at_exposure(tmp_path, monkeypatch):
  from openpilot.selfdrive.ui.onroad import scene_objects as scene
  path = tmp_path / 'objects.json'
  monkeypatch.setattr(scene, 'PACKET', path)
  monkeypatch.setattr(scene, 'camera_clock', lambda: 4.25)
  packet = dict(eof=2_000_000_000, bootEof=4_000_000_000, sources={}, unplaced={'person': 3},
                objects=[['person', 12, -2, None], ['motorcycle', 13, -2, 0.5], ['car', 1000, 2, None]],
                signalHeads={'road': [2, [0, 0], [[25, 1, 6, True, 'red', .2]]]})
  path.write_text(json.dumps(packet))
  rows, ttl, lights, lamp_ttl = scene.cockpit_classifications(2.2)
  actors, _, _, signals = scene.read_scene(2.2, include_signals=True)
  assert rows == list(actors) and len(rows) == 2 and 399 <= ttl <= 400
  assert lights == list(signals) and len(lights) == 1 and 349 <= lamp_ttl <= 350
  assert scene.cockpit_classifications(2.7) == ([], 0, [], 0)


def test_lens_class_disagreement_does_not_duplicate_a_vehicle_or_hide_a_rider():
  road = (sample('road', 3), [('truck', 18., 2., None), ('motorcycle', 8., -2., None)], {})
  wide = (sample('wide', 3), [('car', 18.4, 2.1, None), ('bus', 23., 2., None),
                              ('motorcycle', 8., -2., None), ('person', 8., -2., None)], {})
  assert [row[0] for row in objects.combine([wide, road])['objects']] == ['truck', 'motorcycle', 'bus', 'person']


def test_new_lamp_exposure_does_not_refresh_old_scene(tmp_path, monkeypatch):
  path = tmp_path / 'objects.json'
  monkeypatch.setattr(objects, 'PACKET', path)
  monkeypatch.setattr(objects, 'camera_clock', lambda: 4.92)
  packet = dict(eof=2_000_000_000, bootEof=4_000_000_000, objects=[['car', 5, 1, None]],
                signalSamples={'road': [2.8, 4_800_000_000, [0, 0], [['image', .25, .3, True, 'red', .2, None]]]})
  path.write_text(json.dumps(packet))
  actors, _, _, lamps = objects.read_scene(2.92, include_signals=True)
  assert not actors and lamps[0].color == 'red'
  assert objects.cockpit_classifications(2.92)[2] == list(lamps)
  monkeypatch.setattr(objects, 'camera_clock', lambda: 6.0)
  assert not objects.read_scene(2.92, include_signals=True)[3]


@pytest.mark.parametrize('backend', ['cpu', 'chestnut', 'chestnut-shared', 'efficientdet-cpu', 'unknown'])
def test_detector_trace_roundtrip_for_empty_and_located_exposures(backend):
  from openpilot.cereal import log
  from openpilot.cereal.services import SERVICE_LIST
  service = SERVICE_LIST['sceneDetectorFrame']
  assert service.should_log and service.decimation == 1
  for lens, boxes, lamps, ground in [('wide', 0, 0, 0), ('road', 5, 2, 1)]:
    frame = NS(name=lens, frame=123, boot_eof=456, image_detections=boxes, signal_count=lamps)
    with log.Event.from_bytes(objects.detector_observation(frame, backend, ground).to_bytes()) as msg:
      assert msg.valid and msg.which() == 'sceneDetectorFrame'
      trace = msg.sceneDetectorFrame
      assert (trace.backend, trace.lens, trace.frameId, trace.exposureBootNanos) == (backend, lens, 123, 456)
      assert (trace.imageDetections, trace.signalBoxes, trace.groundObjects) == (boxes, lamps, ground)
