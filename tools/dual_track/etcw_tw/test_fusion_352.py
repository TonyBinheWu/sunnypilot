import os
from pathlib import Path

import numpy as np
import pytest

from . import fusion_352 as full, fusion_tw_v2, native_view, scenes


def test_metrics_keep_longitudinal_error_and_lateral_changes_separate():
  actions = np.zeros((scenes.COUNT, 2, 2))
  actions[0, 1, 0] = .25
  actions[:, 1, 1] = .5
  truth = np.zeros(scenes.COUNT)
  result = full.metrics(actions, truth)
  assert result['mae'] == result['peak'] == [0., .5]
  assert result['lat_delta'] == .25 / scenes.COUNT
  assert result['lat_peak_step'] == [0., .25]
  assert result['long_peak_step'] == [0., 0.]
  with pytest.raises(ValueError):
    full.metrics(actions[:-1], truth)
  actions[5, 1, 1] = np.nan
  with pytest.raises(ValueError):
    full.metrics(actions, truth)


def test_build_rejects_hardware_and_unverified_mapping(monkeypatch, tmp_path):
  from openpilot.common import device_inference
  invalid = tmp_path/'bad'
  monkeypatch.setattr(device_inference, 'PHYSICAL', True)
  with pytest.raises(RuntimeError, match='desktop'):
    full.build_pair(invalid, invalid, invalid, tmp_path)
  monkeypatch.setattr(device_inference, 'PHYSICAL', False)
  invalid.write_bytes(b'incompatible')
  with pytest.raises(ValueError, match='checksum'):
    full.build_pair(invalid, invalid, invalid, tmp_path)
  assert not list(tmp_path.glob('*.onnx'))


@pytest.mark.skipif(not all(os.getenv(k) for k in ('ETCW_ONNX', 'FUSION_V2_ROW', 'FUSION_ALIGNED')), reason='local release inputs')
def test_fusion_row_and_history_preserved(tmp_path):
  import onnx
  base, expanded = full.build_pair(*(Path(os.environ[k]) for k in ('ETCW_ONNX', 'FUSION_V2_ROW', 'FUSION_ALIGNED')), tmp_path)
  full.distill.verified(base, fusion_tw_v2.CANDIDATE)
  net = onnx.load(expanded)
  row, = (w for w in net.graph.initializer if w.name == fusion_tw_v2.HEAD)
  np.testing.assert_array_equal(onnx.numpy_helper.to_array(row)[1], np.load(os.environ['FUSION_V2_ROW'], allow_pickle=False))
  shapes = {node.name: tuple(d.dim_value for d in node.type.tensor_type.shape.dim)
            for node in (*net.graph.input, *net.graph.output)}
  assert shapes['new_img'] == native_view.SHAPE
  assert shapes['state_img_q'] == shapes['next_state_img_q'] == (2, 5, 6, 176, 256)
  assert shapes['outputs'] == (1, 18452)
