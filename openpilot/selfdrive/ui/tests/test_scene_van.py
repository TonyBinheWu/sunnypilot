from concurrent.futures import Future
import hashlib
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_objects, scene_van as van
from openpilot.selfdrive.ui.onroad.scene_motion import SceneMotion


def picture():
  return NS(name='road', frame=1, boot_eof=2, stamp=time.monotonic(), source=NS(width=640, height=360, frame=1, eof=2))


def test_real_asset_and_cpu_graph():
  assert hashlib.sha256(van.MODEL.read_bytes()).hexdigest() == van.MODEL_HASH
  pytest.importorskip('onnxruntime')
  pytest.importorskip('cv2')
  classifier = van.VanClassifier()
  score = classifier.score(np.full((60, 120, 3), 110, np.uint8))
  assert 0 <= score < van.THRESHOLD
  assert classifier.session.get_providers() == ['CPUExecutionProvider']


def test_owned_source_survives_reuse_and_refuses_mismatched_or_invalid_buffer():
  data = bytearray([100]*64*64 + [128]*32*64)
  buf = NS(width=64, height=64, stride=64, uv_offset=4096, data=memoryview(data), frame_id=3)
  pixels = van.CameraPixels.capture(buf, 3, 20)
  data[0] = 0
  assert pixels.data[0] == 100
  assert van.CameraPixels.capture(buf, 4, 20) is None
  buf.uv_offset = len(data)
  assert van.CameraPixels.capture(buf, 3, 20) is None
  buf.uv_offset, buf.height, buf.width, buf.stride = 4096, 4096, 8192, 8192
  assert van.CameraPixels.capture(buf, 3, 20) is None


@pytest.mark.parametrize('detections', [
  [('motorcycle', (.1, .1, .5, .5))], [('car', (-.01, .1, .5, .5))], [('truck', (.7, .1, .3, .5))],
  [('car', (.1, .1, .05, .05))], [('truck', (.1, .1, .5, .04))],
  [('truck', (.1, .1, .5, .5)), ('person', (.12, .15, .4, .4))],
])
def test_eligibility(detections):
  assert van.candidates((360, 640), detections) == []


def test_only_current_crop_promoted_limit_and_rotation(monkeypatch):
  boxes = [('car', (.05, .1, .4, .6)), ('truck', (.60, .2, .26, .4))]
  classifier = van.VanClassifier()
  calls = []
  def score(_, bounds):
    calls.append(bounds)
    return .97
  monkeypatch.setattr(classifier, '_score_once', score)
  unscored = set()
  assert classifier.refine(picture(), boxes, unscored) == [('van', boxes[0][1]), boxes[1]]
  assert unscored == {1}
  assert classifier.refine(picture(), boxes) == [boxes[0], ('van', boxes[1][1])]
  assert len(calls) == 2 and calls[0] != calls[1]
  monkeypatch.setattr(classifier, '_score_once', lambda *_: .899)
  assert classifier.refine(picture(), boxes) == boxes
  bad = picture()
  bad.boot_eof += 1
  assert classifier.refine(bad, boxes) is boxes
  bad = picture()
  bad.stamp -= .61
  assert classifier.refine(bad, boxes) is boxes


def test_worker_never_queues_or_reuses_late_result(monkeypatch):
  classifier = van.VanClassifier()
  detections = [('car', (.1, .1, .5, .5))]
  pending = Future()
  calls = []
  def submit(*args):
    calls.append(args)
    return pending
  monkeypatch.setattr(classifier.pool, 'submit', submit)
  monkeypatch.setattr(van, 'MAX_WAIT', .003)
  assert classifier.refine(picture(), detections) is detections
  assert classifier.refine(picture(), detections) is detections
  assert len(calls) == 1
  pending.set_result(.99)
  latest = Future()
  latest.set_result(.1)
  monkeypatch.setattr(classifier.pool, 'submit', lambda *_: latest)
  assert classifier.refine(picture(), detections) is detections


def test_two_lenses_and_tracking_keep_one_heading_and_one_class():
  primary = picture()
  primary.boot_eof, primary.stamp = 10_000_000_000, 10.
  secondary = NS(name='wide', frame=12, boot_eof=10_015_000_000, stamp=10.015)
  result = scene_objects.combine([(primary, [('car', 16, 2, 1.57)], {'truck': 1}),
                                  (secondary, [('van', 16.1, 2.1, None)], {'van': 1})])
  assert result['objects'] == [('van', 16, 2, 1.57)] and result['unplaced'] == {'van': 1}
  track = SceneMotion()
  for i, kind in enumerate(('car', 'van', 'truck', 'van', 'car')):
    result = track.update([(kind, 12., i*.8)], 10+i*.25, (0., 0.))
  assert result[0][3] == pytest.approx(np.pi/2)
  assert 'van' in scene_objects.DISPLAY_CLASSES


def test_clipped_foot_stays_an_image_label(monkeypatch):
  box = (.8, .4, .18, .4)
  classifier = NS(refine=lambda frame, detected, unscored: [('van', box)])
  lens = scene_objects.Lens('wide', None, classifier)
  frame = scene_objects.LensFrame('wide', 0, 1, 1., None, (1344, 760), None, (), 0., None)
  tracks, image_only = lens.classify(frame, NS(detect=lambda _: [('car', box)]))
  assert tracks == [] and image_only == {'van': 1}


def test_only_unsampled_unique_fresh_body_may_hold_without_coasting_geometry():
  track = SceneMotion()
  def step(stamp, kind, x, unscored=()):
    return track.update([(kind, 10., x)], stamp, (0., 0.), unscored)[0]
  step(1., 'van', 0.)
  assert step(1.2, 'car', .10, {0})[:3] == ('van', 10., .10)
  assert step(1.4, 'truck', .18, {0})[:3] == ('van', 10., .18)
  assert step(1.6, 'car', .25, {0})[:3] == ('car', 10., .25)
  step(2., 'van', .25)
  assert step(2.2, 'truck', .25)[0] == 'truck'
  step(3., 'van', 0.)
  assert step(3.2, 'car', 2., {0})[0] == 'car'
  step(4., 'van', 0.)
  result = track.update([('truck', 10., -.1), ('car', 10., .1)], 4.2, (0., 0.), {0, 1})
  assert [v[0] for v in result] == ['truck', 'car']
