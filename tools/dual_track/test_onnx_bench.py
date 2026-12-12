import numpy as np
import pytest

from .onnx_bench import History, SIZE, cuda_evidence, frame_budget_met, run


def test_phase_ring_matches_rolling_arrays_across_wraps():
  history = History()
  old_images = np.zeros((5, 2, SIZE), np.uint8)
  old_features = np.zeros((96, 512), np.float16)
  inputs = {name: np.empty((1, 12, 128, 256), np.uint8) for name in ('img', 'big_img')}
  inputs['features_buffer'] = np.empty((1, 24, 512), np.float16)
  rng = np.random.default_rng(12345)
  for _ in range(125):
    data = rng.integers(0, 256, 2*SIZE, dtype=np.uint8)
    feature = rng.random(512).astype(np.float16)
    old_images[:-1] = old_images[1:]
    old_images[-1].flat = data
    history.load(data, inputs)
    for i, key in enumerate(('img', 'big_img')):
      np.testing.assert_array_equal(inputs[key].reshape(2, -1), old_images[::4, i])
    np.testing.assert_array_equal(inputs['features_buffer'][0], old_features[::4])
    old_features[:-1] = old_features[1:]
    old_features[-1] = feature
    history.advance(feature)


def test_cuda_results_require_real_compute_on_cuda():
  def node(provider, op):
    return {'cat': 'Node', 'args': {'provider': provider, 'op_name': op}}
  cpu = node('CPUExecutionProvider', 'Conv')
  copy = node('CUDAExecutionProvider', 'MemcpyFromHost')
  with pytest.raises(RuntimeError):
    cuda_evidence([cpu, copy])
  assert cuda_evidence([cpu, copy, node('CUDAExecutionProvider', 'Conv')]) == 2


@pytest.mark.parametrize('case,frames,backend', [('unknown', 60, 'cpu'), ('paired', 9, 'cpu'), ('late', 60, 'automatic')])
def test_no_implicit_provider_or_unbounded_test(case, frames, backend):
  with pytest.raises(ValueError):
    run(case, frames, backend)


@pytest.mark.parametrize('change', [
  {'trigger_observed': False}, {'stopped': {'frame': 2}}, {'completed_frames': 59},
  {'ages_at_least_50_ms': 1}, {'gaps_over_50_ms': 1}, {'unexpected_local_frames': 1},
])
def test_frame_budget_checks_outcomes_and_unrounded_timing(change):
  result = {'trigger_observed': True, 'stopped': None, 'completed_frames': 60, 'requested_frames': 60,
            'ages_at_least_50_ms': 0, 'gaps_over_50_ms': 0, 'unexpected_local_frames': 0,
            'selection_gap_ms': {'max': 50.000}}
  assert frame_budget_met(result)
  assert not frame_budget_met({**result, **change})
