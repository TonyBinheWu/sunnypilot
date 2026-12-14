import numpy as np
import pytest

from openpilot.selfdrive.modeld.yolo_tw_gpu import unpack_edges
from openpilot.selfdrive.modeld.yolo_tw_shadow import Shadow, MS
from tools.dual_track.c4_fusion import Camera, Tracks, fuse, triangulate
from tools.dual_track.chestnut_sim import simulate, PAIR


def camera(f, x):
  return dict(K=[[f, 0, 672], [0, f, 380], [0, 0, 1]], D=[0.]*4, R=np.eye(3).tolist(),
              C=[x, -1.5, 0.], model='pinhole', size=[1344, 760])


RIG = {'id': 'test', 'road': camera(1141.5, 0), 'wide': camera(425.25, .06)}


def features(z):
  return [(672+1141.5*x/z, 380+1141.5*y/z, 672+425.25*(x-.06)/z, 380+425.25*y/z)
          for x, y in [(-.1, .3), (.1, .6), (.2, .4), (-.2, .5)]]


def test_stereo():
  a, b = Camera(**RIG['road']), Camera(**RIG['wide'])
  assert triangulate(a, b, features(5), 0) == pytest.approx(5.)
  assert triangulate(a, b, features(50), 0) is None
  assert triangulate(a, b, features(5), 3*MS) is None
  assert triangulate(a, a, features(5), 0) is None
  assert triangulate(a, b, [features(5)[0]]*4, 0) is None
  assert a.ground((672, 380)) is None
  assert b.ground((0, 500)) is None


def test_cross_fov_and_expiry():
  tracks = Tracks()
  def evidence(t):
    return dict(calibration='test', eof=t*MS, wide_eof=t*MS, cost_ms={'road': 1, 'wide': 1},
                observations=[dict(lens='road', kind='car', box=[.38, .51, .24, .45]),
                              dict(lens='wide', kind='car', box=[.42, .51, .16, .16])])
  sample = dict(level_ground=np.array(True), road_contacts=[[672, 722.45]], wide_contacts=[[666.897, 507.575]],
                feature_matches=features(5), bsm=np.array([True, False]), bsm_valid=np.array(True), bsm_ns=990*MS)
  record = evidence(1000)
  fuse(record, sample, RIG, tracks, (1344, 760))
  assert record['stereo_estimates'][0]['forward_m'] == pytest.approx(5)
  assert record['ground_estimates'][0]['observations'] == [0, 1]
  assert record['oem_blind_spot_left_right'] == [True, False]
  for t, expected in [(1100, 1), (1500, 2)]:
    row = evidence(t)
    fuse(row, dict(sample, road_contacts=[], odometry=np.zeros(3), odometry_from_eof=tracks.last[0]), RIG, tracks, (1344, 760))
    assert row['ground_estimates'][0]['id'] == expected
    assert 'oem_blind_spot_left_right' not in row
  row = evidence(1600)
  fuse(row, {}, RIG, tracks, (1344, 760))
  assert not row['ground_estimates'] and 'stereo_estimates' not in row


def test_roi():
  result = unpack_edges([('car', (.12, .2, .12, .3)), ('person', (.45, .2, .1, .3)), ('car', (.75, .2, .12, .3))], 1/3)
  assert [b[0] for _, b in result] == pytest.approx([.08, 5/6])


def test_schedule():
  heads = {'road': lambda _: [], 'wide': lambda _: [('person', (.8, .1, .05, .2))], 'construction': lambda _: []}
  shadow = Shadow(heads, dict.fromkeys(heads, 2))
  for i, expected in enumerate(['wide', 'construction', 'construction', 'construction', 'wide'], 1):
    t = i*100*MS
    record = shadow.observe(frame=i, eof=t, wide_eof=t+(6*MS if i == 2 else 0), wide_frame=1 if i == 3 else i,
                            calibration='a', published=t+20*MS, deadline=t+50*MS, resident=None, image=None,
                            healthy=True, clock=lambda: 0)
    assert set(record['cost_ms']) == ({'road', expected} if expected else {'road'})


def test_usb():
  assert PAIR == 3244032
  graphs = dict.fromkeys(['road', 'wide', 'construction'], dict(ops=1e9, memory=1e8, readback=120960))
  assert simulate(graphs, 160, 19, 1, 40, 90, 1.5)['eligible_separate_slots'] == []
  assert simulate(graphs, 267.96, 12, 4, 100, 200, .5)['eligible_separate_slots'] == list(graphs)


def test_wide_vehicle_duplicates_and_neighbours():
  boxes = [('truck', (.04, .2, .36, .3)), ('car', (.06, .21, .34, .28)), ('motorcycle', (.06, .21, .34, .28)),
           ('truck', (.55, .2, .36, .3))]
  assert [kind for kind, _ in unpack_edges(boxes, 1/3)] == ['truck', 'motorcycle', 'truck']


def test_no_geometry_without_contacts_or_parallax():
  from tools.dual_track.c4_fusion import feature_pairs
  blank = np.zeros((2, 240, 320), np.uint8)
  assert not feature_pairs(blank, {0: (20, 20, 100, 100, 'road'), 1: (20, 20, 100, 100, 'wide')}, (320, 160))
  with pytest.raises(ValueError):
    Camera(**dict(RIG['road'], R=np.zeros((3, 3))))
