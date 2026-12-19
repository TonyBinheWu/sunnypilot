import json
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_objects as objects, scene_occupancy as occ
from openpilot.selfdrive.ui.onroad.scene_depth import Surface, reconstruct, refine_display, POINT_LIMIT, BAND_LIMIT


def scene():
  def lens(name, stamp):
    return NS(name=name, stamp=stamp, boot_eof=round(stamp*1e9), frame=9, size=(1344, 760), ego=(8., .01),
              calibration=(0., 0., 0., 1.3) if name == 'road' else (0., 0., 0., 0., 0., 0., 1.3))
  return [(lens('road', 9), [('car', 10., .1, None)], {}), (lens('wide', 9.01), [('car', 10.4, .2, None)], {})]


def surface():
  return Surface(9, 9_000_000_000, (), ((10.2, .2, .8), (10.3, .22, .75), (10.4, .24, 1.2)), (), 9.9, (8., .01), 9.)


def test_c4_unique_pair_is_display_only(monkeypatch, tmp_path):
  packet = objects.combine(scene())
  original = packet['objects'].copy()
  file = tmp_path/'observations'
  file.write_text(json.dumps(packet))
  monkeypatch.setattr(objects, 'PACKET', file)
  monkeypatch.setattr(objects, 'camera_clock', lambda: 9.1)
  monkeypatch.setattr(occ, 'read_surface', lambda now: surface())
  result = objects.read_scene(9.1)[0]
  assert result[0][1:3] == pytest.approx((10.14, .1206))
  assert objects.cockpit_classifications(9.1)[0] == list(result)
  assert objects.read_scene(9.1, positions_only=True)[0] == ((None, 10., .1, None),)
  assert objects.read_scene(9.66)[0] == ()
  cluster = objects.cluster_observations(packet, 9.1, 9.1)
  assert cluster.drivingSceneObjects.objects[0].forward == 10.
  assert packet['objects'] == original


@pytest.mark.parametrize('change', ['skew', 'duplicate', 'calibration', 'clock', 'id', 'missing', 'ambiguous', 'motion', 'source'])
def test_no_depth_correction_on_disagreement(change):
  pair = scene()
  wide = pair[1][0]
  if change == 'skew':
    wide.boot_eof += 20_000_000
  if change == 'duplicate':
    pair[1][1].append(('car', 10., .1, None))
  if change == 'calibration':
    wide.calibration = (.2, *wide.calibration[1:])
  if change == 'motion':
    wide.ego = (32., 0.)
  if change == 'source':
    wide.size = (1928, 1208)
  packet = objects.combine(pair)
  packet = json.loads(json.dumps(packet))
  s = surface()
  if change == 'clock':
    packet['sources']['road'][1] += 1
  if change == 'id':
    packet['sources']['road'][0] += 1
  if change == 'missing':
    s = Surface()
  if change == 'ambiguous':
    packet['objects'].append(['person', 10.1, .8, None])
  assert refine_display(packet['objects'], packet, s) == packet['objects']


def test_ground_never_supplies_object_depth_or_overrides_conflicting_raised_returns():
  packet = objects.combine(scene())
  original = packet['objects']
  points = ((10.5, -.1, .1), (10.5, .1, 0.), (10.5, .3, -.05))

  def apply(rays):
    return refine_display(original, packet, Surface(9, 9_000_000_000, points=rays))

  assert apply(points)[0][1:3] == pytest.approx((10.08, .12))
  assert apply(tuple((10.1, b, z) for _, b, z in points)) == apply(points)
  assert apply(points[:2]) == original
  assert apply(points + ((8.7, .1, .8),)) == original
  assert apply(points + ((10.2, .1, .8),)) == original
  assert apply(tuple((a, b+.25, z) for a, b, z in points)) == original


def test_c4_limits_idle_pool_to_authorized_cores_and_verifies_scheduler(monkeypatch):
  calls = []
  worker = occ.SceneOccupancy(idle_cores={0, 1, 4, 5, 6, 7})
  assert worker.idle_cores == {1, 4}
  assert occ.SceneOccupancy(idle_cores={0}).idle_cores == {0}
  assert not occ.SceneOccupancy().idle_cores
  cpu = NS(SCHED_IDLE=5, sched_param=int, sched_setscheduler=lambda *args: calls.append(args),
           sched_setaffinity=lambda *args: calls.append(args), sched_getscheduler=lambda pid: 5,
           sched_getaffinity=lambda pid: {1, 4})
  monkeypatch.setattr(occ, 'os', cpu)
  occ.idle_depth_worker(worker.idle_cores)
  assert calls == [(0, 5, 0), (0, worker.idle_cores)]
  cpu.sched_getscheduler = lambda pid: 0
  with pytest.raises(RuntimeError):
    occ.idle_depth_worker(worker.idle_cores)
  cpu.sched_getscheduler = lambda pid: 5
  cpu.sched_getaffinity = lambda pid: {6}
  with pytest.raises(RuntimeError):
    occ.idle_depth_worker(worker.idle_cores)


def test_depth_intervals_and_hard_limits():
  inverse = np.linalg.inv(np.array([[672,1141.5,0],[380,0,1141.5],[1,0,0]]))
  roi = occ.optical_crop(1344, 760, 1141.5)
  hits = np.zeros((1,43,36,64), np.float32)
  free = np.ones_like(hits)
  hits[0, 6:16, 14, 34] = .1
  free[0, :, 14, 34] = 1 - hits[0, :, 14, 34].cumsum()
  cells, points, bands = reconstruct(hits, np.maximum(free, 0), inverse, 1.4, roi)
  assert cells == points == [] and len(bands) == 1
  hits[0, 11] = .45
  cells, points, bands = reconstruct(hits, np.maximum(free, 0), inverse, 1.4, roi)
  assert len(cells) <= occ.CELL_LIMIT and len(points) == POINT_LIMIT and len(bands) <= BAND_LIMIT
  free.fill(np.nan)
  assert reconstruct(hits, free, inverse, 1.4, roi) == ([], [], [])


def test_depth_packet_expires_and_never_coasts_across_suspend(tmp_path, monkeypatch):
  monkeypatch.setattr(occ, 'PACKET', tmp_path/'packet')
  monkeypatch.setattr(occ, 'camera_clock', lambda: 9.1)
  occ.PACKET.write_text(json.dumps(dict(frame=9, bootEof=9000000000, stamp=9, cells=[], points=surface().points, motion=[8.,0.])))
  sample = occ.read_surface(9.1)
  assert sample.display(9.1).points[0][0] == pytest.approx(9.4)
  assert not sample.display(9.6).points
  assert not sample.display(9.91).points
  monkeypatch.setattr(occ, 'camera_clock', lambda: 20.)
  assert not occ.read_surface(9.15).points
