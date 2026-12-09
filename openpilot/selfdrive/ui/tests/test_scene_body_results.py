import json
from threading import Event
import time
from types import SimpleNamespace

import pytest

from openpilot.selfdrive.ui.onroad import scene_body_results as body
from openpilot.selfdrive.ui.onroad import scene_objects as scene


def frame(name='road', number=1, age=.002, slots=None):
  stamp, boot = time.monotonic()-age, round((body.camera_clock()-age)*1e9)
  return SimpleNamespace(name=name, frame=number, boot_eof=boot, stamp=stamp, body_slots=slots,
                         source=SimpleNamespace(frame=number, eof=boot, width=640, height=360))


def publish(results, f, index):
  results.add(body.exposure(f), index)


def test_classification_releases_sensor_pixels_after_subtype_handoff():
  retained = []
  def refine(observation, boxes, unscored):
    retained.append(observation.source)
    return boxes

  pixels = object()
  observation = scene.LensFrame('road', 1, 1, 0., None, (640, 360), None, (), 0., None, pixels)
  lens = scene.Lens('road', None, SimpleNamespace(refine=refine))
  assert lens.classify(observation, SimpleNamespace(detect=lambda image: [])) == ([], {})
  assert retained == [pixels]
  assert observation.source is None


def test_individual_results_keep_position_heading_and_exact_fused_association(tmp_path):
  r = body.BodyResults(tmp_path/'labels.json')
  road, wide = frame(slots={5: 0, 2: 'truck'}), frame('wide', 8, slots={1: 0, 3: 1, 4: 'car'})
  observations = [(road, [('car', 14., 2., 1.57)], {'truck': 1}), (wide, [('car', 14.1, 2.1, None), ('car', 11., -3., None)], {'car': 1})]
  for i in (1, 3, 4):
    publish(r, wide, i)
  publish(r, road, 2)
  original = scene.combine(observations)
  now, boot = time.monotonic(), body.camera_clock()
  pkt = json.loads(json.dumps(original))
  applied = body.apply_results(pkt, now, boot, r.path)
  assert len(applied) == 4 and pkt['objects'] == [('van', 14., 2., 1.57), ('van', 11., -3., None)]
  assert pkt['unplaced'] == {'van': 1}  # One unpositioned body per lens may be the same vehicle.
  # The same indices or frame number on a different exposure must stay generic.
  for f in (road, wide):
    f.boot_eof += 1
  new = scene.combine(observations)
  assert body.apply_results(new, now, boot, r.path) == []
  assert new['objects'] == original['objects'] and new['unplaced'] == original['unplaced']
  for f in (road, wide):
    f.boot_eof -= 1
    f.stamp += .001
  assert body.apply_results(scene.combine(observations), now, boot, r.path) == []


def test_worker_does_not_block_geometry_or_queue_superseded_frames(tmp_path, monkeypatch):
  worker = body.AsyncBodies(tmp_path/'labels.json')
  entered, resume = Event(), Event()
  seen = []
  def score(pixels, _bounds):
    seen.append(pixels.frame)
    entered.set()
    assert resume.wait(.4)
    return 1.
  monkeypatch.setattr(worker, '_score_once', score)
  box = [('car', (.1, .1, .3, .4))]
  initial = frame(number=1)
  assert worker.refine(initial, box) is box
  assert entered.wait(.15)
  for i in range(2, 8):
    worker.refine(frame(number=i), box)
  wide = frame('wide', 20)
  assert worker.refine(wide, box) is box
  resume.set()
  worker.pending.result(timeout=1)
  assert seen == [1, 7, 20]
  assert {key[1] for key in worker.results.accepted} == {1, 7, 20}
  assert worker.refine(frame(number=21, age=1.), box) is box
  assert seen == [1, 7, 20]


@pytest.mark.parametrize('clock', ['mono', 'boot'])
def test_old_secondary_source_never_updates_a_visible_pair_after_expiry_or_suspend(tmp_path, clock):
  r = body.BodyResults(tmp_path/'labels.json')
  f = frame(slots={0: 0})
  publish(r, f, 0)
  pkt = scene.combine([(f, [('truck', 12., 2., None)], {})])
  now, boot = time.monotonic(), body.camera_clock()
  assert body.apply_results(pkt, now+int(clock=='mono'), boot+int(clock=='boot'), r.path) == []
  assert pkt['objects'][0][0] == 'truck'


def test_sidecar_refines_only_the_selected_visible_previous_pair(tmp_path, monkeypatch):
  r = body.BodyResults(tmp_path/'labels.json')
  previous = frame(number=4, age=.20, slots={0: 0})
  new = frame(number=5, slots={0: 0})
  old_packet = scene.combine([(previous, [('car', 15., 2., 1.2)], {})])
  new_packet = scene.combine([(new, [('truck', 10., 1., None)], {})])
  new_packet['previousPair'] = old_packet
  path = tmp_path/'scene.json'
  path.write_text(json.dumps(new_packet))
  monkeypatch.setattr(scene, 'PACKET', path)
  monkeypatch.setattr(body, 'PACKET', r.path)
  publish(r, new, 0)
  assert scene.read_scene(time.monotonic())[0] == (('car', 15., 2., 1.2),)
  publish(r, previous, 0)
  assert scene.read_scene(time.monotonic())[0] == (('van', 15., 2., 1.2),)
  assert json.loads(path.read_text()) == json.loads(json.dumps(new_packet))


def test_ambiguous_secondary_match_cannot_replace_either_vehicle(tmp_path):
  r = body.BodyResults(tmp_path/'labels.json')
  primary, second = frame(), frame('wide', 2, slots={0: 0})
  packet = scene.combine([(primary, [('car', 10., .1, None), ('car', 10., -.1, None)], {}),
                          (second, [('car', 10., 0., 1.1)], {})])
  publish(r, second, 0)
  assert body.apply_results(packet, time.monotonic(), body.camera_clock(), r.path) == []
  assert all(obj[0] == 'car' for obj in packet['objects'])
