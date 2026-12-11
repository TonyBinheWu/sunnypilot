import json
import math
from types import SimpleNamespace

import cv2
import numpy as np
import pyray as rl
import pytest

from openpilot.selfdrive.ui.layout_profile import device_layout
from openpilot.selfdrive.ui.onroad import scene_objects, scene_signals, scene_yolox
from openpilot.selfdrive.ui.onroad.reality_scene import RealityScene, SIGNAL_COLORS


def observation(i, name, speed=8.0, rate=0.04, color='red', height=5.5):
  t = i * 0.25
  angle = rate * t
  df, dr = (speed * math.sin(angle) / rate, speed * (1 - math.cos(angle)) / rate) if rate else (speed * t, 0.0)
  c, s = math.cos(angle), math.sin(angle)
  forward, right = c * (35 - df) + s * (4 - dr), -s * (35 - df) + c * (4 - dr)
  focal = 560.0 if name == 'road' else 420.0
  proj = np.array([[320.0, focal, 0.0], [180.0, 0.0, focal], [1.0, 0.0, 0.0]])
  u, v = 320.0 + right / forward * focal, 180.0 + (1.45 - height) / forward * focal
  w, h = focal * 1.5 / forward, focal * 0.48 / forward
  image = np.zeros((360, 640, 3), np.uint8)
  cv2.circle(image, (round(u), round(v)), max(2, round(h * 0.25)), {'red': (20, 20, 240), 'green': (40, 240, 20)}[color], -1)
  frame = scene_objects.LensFrame(name, i, int((1 + t) * 1e9), 1 + t, image, (640, 360), np.linalg.inv(proj), (0.0, 0.0, 0.0, 1.45), focal, (speed, rate))
  return frame, ((u - w / 2) / 640, (v - h / 2) / 360, w / 640, h / 360), (forward, right, height)


def test_two_lenses_to_chase_renderer_with_measured_height_and_colour(tmp_path, monkeypatch):
  lenses = [scene_objects.Lens(name, None, signals=True) for name in ('road', 'wide')]
  for i in range(7):
    batch = []
    for lens in lenses:
      frame, box, truth = observation(i, lens.name)
      tracks, missing = lens.classify(frame, SimpleNamespace(detect=lambda _, box=box: [('traffic light', box)]))
      assert not tracks and not missing
      batch.append((frame, tracks, missing))
    packet = scene_objects.combine(batch)
    if i == 0:
      (marker,) = scene_signals.visible_signals(packet['signalHeads'], frame.stamp + 0.1)
      assert marker.reference == 'bearing' and marker.color == 'unknown'
      scene = RealityScene(device_layout('c4'), compact_chase=True)
      scene.signals = [marker]
      assert scene.geometry(rl.Rectangle(0, 0, 476, 240), None, None)
  monkeypatch.setattr(scene_objects, 'PACKET', tmp_path / 'objects.json')
  monkeypatch.setattr(scene_objects, 'camera_clock', lambda: frame.stamp)
  scene_objects.PACKET.write_text(json.dumps(packet))
  objs, _, _, signals = scene_objects.read_scene(frame.stamp, positions_only=True, include_signals=True)
  assert not objs and len(signals) == 1
  assert signals[0][:3] == pytest.approx(truth, abs=0.04)
  assert signals[0][3:5] == (True, 'red')
  assert not scene_objects.cluster_observations(packet, frame.stamp, frame.stamp).drivingSceneObjects.objects
  scene = RealityScene(device_layout('c4'), compact_chase=True)
  rect = rl.Rectangle(0, 0, 476, 240)

  def bulb_y(height):
    scene.signals = [(*signals[0][:2], height, *signals[0][3:])]
    faces = scene.geometry(rect, None, None)
    (vertices,) = [vs for vs, color in faces if color.r << 16 | color.g << 8 | color.b == SIGNAL_COLORS['red']]
    return sum(v.y for v in vertices) / len(vertices)

  assert bulb_y(5.5) < bulb_y(2.5)
  assert not scene.geometry(rect, None, None, model_only=True)
  assert scene_objects.read_scene(frame.stamp + 0.7, include_signals=True) == ((), (), (), ())


@pytest.mark.parametrize('failure', ['stationary', 'no_pose', 'clipped', 'ambiguous', 'below_ground', 'gap', 'no_calibration'])
def test_unconstrained_heads_do_not_acquire_positions(failure):
  tracker = scene_signals.SignalHeads()
  for i in range(7):
    f, box, _ = observation(i, 'road', speed=0.0 if failure == 'stationary' else 8.0, height=-1.0 if failure == 'below_ground' else 5.0)
    if failure == 'no_pose':
      f.ego = None
    if failure == 'no_calibration':
      f.inverse = None
    if failure == 'clipped':
      box = (-0.01, *box[1:])
    if failure == 'gap':
      f.stamp += i
    # Two close but non-overlapping housings can have ambiguous associations.
    neighbour = (box[0], box[1] + box[3] * 1.1, box[2], box[3])
    heads = tracker.update(f, [box, neighbour] if failure == 'ambiguous' else [box])
    if failure in ('no_pose', 'clipped', 'no_calibration'):
      assert not heads
    else:
      assert all(head[0] == 'bearing' for head in heads)


def test_phase_transition_unknown_until_observed_twice_then_clear_on_loss():
  tracker = scene_signals.SignalHeads()
  for i in range(7):
    f, box, _ = observation(i, 'road', color='red' if i < 5 else 'green')
    heads = tracker.update(f, [box])
    if i >= 4:
      assert heads[0][4] == {4: 'red', 5: 'unknown', 6: 'green'}[i]
  f.image[:] = 45
  assert scene_signals.lamp_sample(f.image, box) == ('unknown', 0.5)
  assert not tracker.update(f, [])


def test_detector_keeps_coco_traffic_light_box():
  output = np.zeros((1, 1, 85), np.float32)
  output[0, 0, 4] = output[0, 0, 5 + 9] = 0.9
  boxes = scene_yolox.decode(output, np.zeros((1, 2)), np.ones((1, 1)), include_signals=True)
  assert boxes[0]['kind'] == scene_objects.CLASSES[9] == 'traffic light'


def test_angular_expansion_needs_consistent_observed_size_and_baseline():
  world = np.array([40.0, 0.0, 3.0])
  rays = []
  for travel in (0.0, 2.0, 4.0, 6.0, 8.0, 10.0):
    origin = np.array([travel, 0.0, 1.5])
    delta = world - origin
    distance = np.linalg.norm(delta)
    rays.append((origin, delta / distance, 0.9 / distance))
  assert scene_signals.intersection(rays) == pytest.approx(world)
  assert scene_signals.intersection([(o, d, 0.03) for o, d, _ in rays]) is None
  origin, direction, scale = rays[2]
  rays[2] = origin, direction, scale * 1.5
  assert scene_signals.intersection(rays) is None


def test_known_depth_stays_at_rest_while_fresh_and_similar_heads_remain_separate():
  tracker = scene_signals.SignalHeads()
  for i in range(7):
    f, box, truth = observation(i, 'road', rate=0.0)
    heads = tracker.update(f, [box])
  assert len(heads) == 1
  # No spurious integrated movement between the synthetic moving and parked samples.
  tracker.ego = f.ego = (0.0, 0.0)
  for _ in range(20):
    f.stamp += 0.25
    heads = tracker.update(f, [box])
    assert heads[0][:3] == pytest.approx(truth)
  other = (*heads[0][:1], heads[0][1] + 2.0, *heads[0][2:])
  sources = {'road': (f.stamp, f.ego, (heads[0], other)), 'wide': (f.stamp, f.ego, heads)}
  assert len(scene_signals.visible_signals(sources, f.stamp + 0.2)) == 2


def test_signal_detections_do_not_take_ground_target_slots():
  n = 48
  grid = np.column_stack((np.arange(n) * 4, np.zeros(n)))
  classes = np.r_[np.full(16, 9), np.full(32, 2)]
  result = scene_yolox.decode_candidates(np.zeros((n, 4)), np.linspace(0.95, 0.5, n), classes, grid, np.ones((n, 1)), 0.35)
  assert sum(box['kind'] == 'car' for box in result) == 24
  assert sum(box['kind'] == 'traffic light' for box in result) == 12


def test_fresh_empty_lens_supersedes_its_old_pair_and_keeps_the_other_lens(tmp_path, monkeypatch):
  path = tmp_path / 'objects.json'
  monkeypatch.setattr(scene_objects, 'PACKET', path)
  monkeypatch.setattr(scene_objects, 'camera_clock', lambda: 4.2)

  def packet(stamp, cameras, heads):
    return {'eof': int(stamp * 1e9), 'bootEof': int(stamp * 1e9), 'sources': cameras, 'objects': [], 'signalHeads': heads}

  def head(y):
    return (4.0, (0.0, 0.0), [(15.0, y, 5.0, False, 'yellow', 0.5)])

  pair = packet(4.0, {'road': [], 'wide': []}, {'road': head(1.0), 'wide': head(-5.0)})
  fresh = packet(4.2, {'road': []}, {})
  path.write_text(json.dumps(dict(fresh, previousPair=pair)))
  signals = scene_objects.read_scene(4.2, include_signals=True)[-1]
  assert len(signals) == 1 and signals[0][1] == -5.0
  assert not scene_objects.read_scene(4.6, include_signals=True)[-1]


@pytest.mark.parametrize('calibrated', [True, False])
def test_stopped_cold_start_without_pose_through_native_renderer(calibrated, tmp_path, monkeypatch):
  lenses = [scene_objects.Lens(name, None, signals=True) for name in ('road', 'wide')]
  monkeypatch.setattr(scene_objects, 'PACKET', tmp_path / 'objects.json')
  scene = RealityScene(device_layout('c4'), compact_chase=True)
  for i, phase in enumerate(('red', 'red', 'green', 'green', None)):
    batch = []
    for lens in lenses:
      frame, box, _ = observation(i, lens.name, speed=0, rate=0, color=phase or 'red')
      frame.standstill, frame.ego = True, None
      if not calibrated:
        frame.inverse, frame.calibration, frame.focal_length = None, (), 0.0
      boxes = [('traffic light', box)] if phase else []
      tracks, missing = lens.classify(frame, SimpleNamespace(detect=lambda _, result=boxes: result))
      assert not tracks and not missing
      batch.append((frame, tracks, missing))
    packet = scene_objects.combine(batch)
    assert not packet['objects']
    scene_objects.PACKET.write_text(json.dumps(packet))
    monkeypatch.setattr(scene_objects, 'camera_clock', lambda t=frame.stamp: t)
    scene.signals = scene_objects.read_scene(frame.stamp, positions_only=True, include_signals=True)[-1]
    faces = scene.geometry(rl.Rectangle(0, 0, 476, 240), None, None)
    if phase is None:
      assert not scene.signals and not faces
    else:
      (marker,) = scene.signals
      assert marker.reference == ('bearing' if calibrated else 'image')
      assert marker.color == ('unknown', 'red', 'unknown', 'green')[i]
      assert faces
      assert {c.r << 16 | c.g << 8 | c.b for _, c in faces} & set(SIGNAL_COLORS.values()) == (
        {SIGNAL_COLORS[marker.color]} if marker.color != 'unknown' else set()
      )


def test_positioned_wide_head_replaces_only_its_matching_road_direction():
  left = ('bearing', -0.12, 0.13, True, 'green', 0.8, 1.4)
  right = ('bearing', 0.20, 0.10, True, 'unknown', 0.5, 1.4)
  metric = (20.0, -2.4, 4.0, True, 'green', 0.8)
  sources = {'road': (2.0, (0.0, 0.0), (left, right)), 'wide': (2.0, (0.0, 0.0), (metric,))}
  positioned, marker = scene_signals.visible_signals(sources, 2.1)
  assert positioned == metric and marker.x == 0.20
  assert not scene_signals.visible_signals(sources, 2.6)


def test_standstill_marker_replaced_with_metric_depth_after_pullaway():
  tracker = scene_signals.SignalHeads()
  for i in range(8):
    parked = i < 2
    f, box, truth = observation(max(0.0, i - 1.5), 'road', speed=8.0, rate=0.0)
    f.stamp = 1 + i * 0.25
    f.standstill = parked
    heads = tracker.update(f, [box])
    assert len(heads) == 1
    if i <= 2:
      assert heads[0][0] == 'bearing'
  assert heads[0][:3] == pytest.approx(truth, abs=0.1)


def test_stopped_bulb_box_merges_into_its_housing_without_collapsing_two_neighbours():
  image = np.zeros((100, 200, 3), np.uint8)
  cv2.circle(image, (49, 30), 4, (10, 10, 245), -1)
  housing = (0.20, 0.2, 0.30, 0.2)
  bulb = (0.21, 0.22, 0.08, 0.16)
  neighbour = (0.52, 0.2, 0.30, 0.2)
  found = list(scene_signals.signal_housings(image, [housing, bulb, neighbour]))
  assert len(found) == 2
  assert found[0][0] == pytest.approx(housing)
  assert found[0][1][0] == 'red' and found[0][1][1] < 1 / 3
  assert found[1] == (neighbour, ('unknown', 0.5))


@pytest.mark.parametrize('cx, expected', [(23, 'red'), (18, 'unknown')])
def test_stopped_tight_housing_keeps_only_its_own_lamp(cx, expected):
  image = np.zeros((100, 100, 3), np.uint8)
  cv2.circle(image, (cx, 30), 4, (10, 10, 245), -1)
  box = (0.20, 0.20, 0.33, 0.19)
  assert scene_signals.lamp_sample(image, box)[0] == 'unknown'
  assert list(scene_signals.signal_housings(image, [box]))[0][1][0] == expected


def test_moving_direction_compensates_yaw_and_expires_by_age_or_travel():
  bearing = ('bearing', 0.2, 0.1, True, 'red', 0.4, 1.45)
  image = ('image', 0.45, 0.3, True, 'red', 0.4, None)
  sources = {'road': (2.0, (10.0, 0.3), (bearing, image))}
  (marker,) = scene_signals.visible_signals(sources, 2.2)
  assert marker.x == pytest.approx(math.tan(math.atan(0.2) - 0.06))
  assert marker.y == pytest.approx(0.1 / (math.cos(0.06) + 0.2 * math.sin(0.06)))
  assert not scene_signals.visible_signals(sources, 2.36)
  assert not scene_signals.visible_signals({'wide': (2.0, (30.0, 0), (bearing,))}, 2.15)


def test_clipped_red_lamp_needs_a_red_fringe_and_no_other_lit_aperture():
  image = np.zeros((60, 100, 3), np.uint8)
  box = (.2, .25, .6, .5)
  cv2.circle(image, (30, 30), 6, (5, 195, 255), -1)
  assert scene_signals.lamp_sample(image, box)[0] == 'yellow'
  cv2.circle(image, (30, 30), 8, (20, 15, 195), 3)
  color, pos = scene_signals.lamp_sample(image, box)
  assert color == 'red' and 0 < pos < 1/3
  cv2.circle(image, (70, 30), 6, (20, 240, 15), -1)
  assert scene_signals.lamp_sample(image, box)[0] == 'unknown'


def test_weak_rising_housing_requires_current_red_and_a_recent_strong_anchor():
  detector = object.__new__(scene_yolox.YoloDetector)
  detector.confirmed = {}
  frame = SimpleNamespace(image=np.zeros((100, 100, 3), np.uint8), size=(100, 100), name='road', boot_eof=1_000_000_000)

  def tick(top, score):
    frame.boot_eof += 250_000_000
    box = dict(kind='traffic light', score=score, box=[20, top, 60, top+20])
    return detector.confirm_frame(frame, [box], frame.size, .4)

  assert tick(60, .5)
  assert not tick(48, .37)
  assert tick(60, .5)
  for top in (48, 36, 24):
    frame.image.fill(0)
    cv2.circle(frame.image, (27, top+10), 4, (10, 10, 235), -1)
    assert bool(tick(top, .37)) == (top != 24)


def test_overhead_direction_stays_visible_and_preserves_left_right_order():
  def center(x, y):
    faces = []
    marker = scene_signals.SignalDirection('bearing', x, y, True, 'red', .18)
    from openpilot.selfdrive.ui.onroad.reality_scene import draw_signal_direction
    draw_signal_direction(faces, rl.Rectangle(0, 0, 476, 240), dict(vehicle_x=0, vehicle_y=0), marker)
    points = faces[0][0]
    return np.mean([p.x for p in points]), np.mean([p.y for p in points])

  left, high = center(-.1, .5)
  right, low = center(.1, .05)
  assert left < .435*476 < right and 24 < high < low


def test_reobserve_housing_requires_unique_current_pixels():
  rng = np.random.default_rng(123)
  original = np.zeros((80, 100, 3), np.uint8)
  original[24:36, 30:46] = rng.integers(0, 255, (12, 16, 3), dtype=np.uint8)
  box = (.30, .30, .16, .15)
  current = np.roll(original, 6, axis=1)
  (updated,) = scene_signals.refreshed_boxes(original, current, [box])
  assert updated == pytest.approx((.36, .30, .16, .15))
  assert not scene_signals.refreshed_boxes(original, np.zeros_like(original), [box])
  current[24:36, 16:32] = original[24:36, 30:46]
  assert not scene_signals.refreshed_boxes(original, current, [box])
