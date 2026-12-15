import json

import numpy as np
import pytest

from openpilot.sunnypilot.modeld_v2.foveation import CameraWarp, SENSORS
from openpilot.system.camerad.cameras.nv12_info import get_nv12_info
from .full_view import side_view
from .scenes import COUNT, VIEWS, WARMUP, panel, scores, selected_pairs, target


@pytest.mark.parametrize('size', SENSORS)
@pytest.mark.parametrize('padded', [True, False])
@pytest.mark.parametrize('rpy', ([0., 0., 0.], [-.01, .031, -.048]))
def test_side_geometry(size, padded, rpy):
  w = get_nv12_info(*size)[0] if padded else size[0]
  stock, sides = [CameraWarp(size, rpy, padded=padded, expanded=False, periphery=fn) for fn in (None, side_view)]
  np.testing.assert_array_equal(stock.indices[0], sides.indices[0])
  a, b = stock.indices[1], sides.indices[1]
  np.testing.assert_array_equal(a[:, :, 64:192], b[:, :, 64:192])
  np.testing.assert_array_equal(a // w, b // w)
  assert np.ptp(a[:4] % w) < np.ptp(b[:4] % w)
  assert sides.clipped[1] <= stock.clipped[1]


def test_route_separation(tmp_path):
  keys = ['a'*64, 'b'*64]
  rows = {}
  for key, split in zip(keys, ('development', 'validation'), strict=True):
    folder = tmp_path/key
    folder.mkdir()
    (folder/'complete.json').write_text(json.dumps({'route_group': 'one'}))
    rows[key] = {'scene': 'junction', 'first': 200, 'split': split}
  with pytest.raises(ValueError, match='crosses'):
    panel(tmp_path, rows)
  (folder/'complete.json').write_text(json.dumps({'route_group': 'two'}))
  assert len(panel(tmp_path, rows)) == 2
  rows[key]['scene'] = 'not-reviewed'
  with pytest.raises(ValueError, match='annotation'):
    panel(tmp_path, rows)


def test_window_is_exact_and_fails_on_gaps():
  rows = [(i, i+1, (), 0, [], 0., i+1000, i*50_000_000) for i in range(300)]
  selected = selected_pairs(rows, 210)
  assert selected[WARMUP][0] == 210 and selected[-1][0] == 210 + COUNT - 1
  for i in (90, 224):
    with pytest.raises(ValueError):
      selected_pairs(rows[:i]+rows[i+1:], 210)


def test_observation_time_and_authority():
  ms = 1_000_000
  accel = [(i*ms, i/1000.) for i in range(0, 501, 10)]
  active = [(i*ms, False) for i in range(0, 501, 10)]
  assert target((accel, active), 100*ms) == pytest.approx(.4)
  for change in [True, None]:
    a, c = accel.copy(), active.copy()
    if change:
      c[15] = (150*ms, True)
    else:
      a[40] = (400*ms, None)
    with pytest.raises(ValueError):
      target((a, c), 100*ms)
  for rows in ((accel[:39], active), (accel, active[:20]+active[28:])):
    with pytest.raises(ValueError, match='coverage'):
      target(rows, 100*ms)


def test_comparison_is_not_a_stock_similarity_ranking():
  pred = np.zeros((COUNT, len(VIEWS), 5))
  pred[:, 1, :] = [2., -1., .1, .2, .3]
  actual = -np.ones(COUNT)
  result = scores(pred, actual)
  np.testing.assert_allclose(result[0], [1., 0., 0., 0.])
  np.testing.assert_allclose(result[1], [0., 2., .2, 0.])
  pred[-1, 1, 0] = np.nan
  with pytest.raises(ValueError):
    scores(pred, actual)
