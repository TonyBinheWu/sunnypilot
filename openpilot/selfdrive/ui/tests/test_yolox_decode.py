import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_yolox as yolo


def dense_reference(out, grid, strides, threshold, signals):
  p = out[0]
  labels = p[:, 5:].argmax(axis=1)
  scores = p[:, 4] * p[np.arange(len(p)), 5 + labels]
  decoded = yolo.decode_candidates(p[:, :4], scores, labels, grid, strides, threshold)
  return decoded if signals else [d for d in decoded if d['kind'] != 'traffic light']


@pytest.mark.parametrize("size", [yolo.INPUT, yolo.ROAD_INPUT, yolo.QUALITY_INPUT])
@pytest.mark.parametrize("signals", [True, False])
def test_dense_and_filtered_decoders_match_for_strided_heads(size, signals):
  grid, strides = yolo.output_grid(size)
  rng = np.random.default_rng(12)
  out = rng.random((1, len(grid), 170), dtype=np.float32)[:, :, ::2]
  out[:, :, 4] *= .1
  foreground = rng.choice(len(grid), size=55, replace=False)
  out[0, foreground, 4] = .8
  out[0, foreground, 5 + rng.choice([*yolo.NAMES, 4, 79], size=len(foreground))] = 1
  out.flags.writeable = False
  assert yolo.decode(out, grid, strides, .25, include_signals=signals) == dense_reference(out, grid, strides, .25, signals)


def test_global_winner_ties_thresholds_and_nonprobability_values():
  p = np.zeros((12, 85), np.float32)
  p[:, 4] = 1.
  p[0, [5 + 4, 5 + 7]] = [.9, .8]       # unsupported winner outranks truck
  p[1, [5 + 4, 5 + 7]] = [.9, .9]       # tie goes to earliest unsupported class
  p[2, [5 + 2, 5 + 4]] = [.9, .9]       # earliest class is the car
  p[3, [5 + 1, 5 + 9]] = [.5, .5]       # earliest supported tie at threshold
  p[4, 5 + 9] = 1.                      # upper confidence bound is inclusive
  p[5, 5 + 7] = np.nextafter(np.float32(1), np.float32(2))
  p[6, [4, 5 + 2]] = [.25, 3.]          # valid product, class outside [0,1]
  p[7, [5, 5 + 79]] = [1., np.nan]
  p[8, [4, 5 + 2]] = [np.nan, 1.]
  p[9, [4, 5 + 1]] = [1., np.inf]
  p[10, [0, 5 + 7]] = [np.nan, .75]
  p[11, 5] = np.nextafter(np.float32(.5), np.float32(0))
  grid = np.column_stack((np.arange(len(p)) * 8, np.zeros(len(p))))
  strides = np.ones((len(p), 1))
  result = yolo.decode(p[None], grid, strides, .5, include_signals=True)
  assert result == dense_reference(p[None], grid, strides, .5, True)
  assert [d['kind'] for d in result] == ['traffic light', 'car', 'car', 'bicycle']


def test_empty_background_and_invalid_output_shapes():
  grid, strides = yolo.output_grid(yolo.INPUT)
  out = np.zeros((1, len(grid), 85), np.float32)
  assert yolo.decode(out, grid, strides) == []
  assert yolo.decode(out[:, :0], grid[:0], strides[:0]) == []
  with pytest.raises(ValueError, match="unexpected YOLOX output"):
    yolo.decode(out[:, :, :84], grid, strides)
  with pytest.raises(ValueError, match="unexpected YOLOX output"):
    yolo.decode(out[:, 1:], grid, strides)


def test_all_candidates_keep_order_and_limit_under_score_ties():
  p = np.zeros((45, 85), np.float32)
  p[:, 4] = 1.
  labels = [9, 3, 0] * 15
  p[np.arange(len(p)), 5 + np.array(labels)] = .5
  g = np.column_stack((np.arange(len(p)) * 8, np.zeros(len(p))))
  s = np.ones((len(p), 1))
  result = yolo.decode(p[None], g, s, .5, include_signals=True)
  assert result == dense_reference(p[None], g, s, .5, True)
  assert [d['kind'] for d in result] == ['traffic light', 'motorcycle', 'person'] * 12
