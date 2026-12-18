"""The desktop precision comparison must reject drift in any of the recurrent states."""
import numpy as np
import pytest

from .lat2v3_precision import OUTPUTS, compare


def packet():
  return {k: np.zeros(shape, dtype=dtype) for k, (shape, dtype) in OUTPUTS.items()}


@pytest.mark.parametrize('key', OUTPUTS)
def test_reject_mismatch(key):
  before, after = packet(), packet()
  after[key].flat[-1] = 1
  with pytest.raises(ValueError):
    compare(before, after)


def test_all_outputs():
  before, after = packet(), packet()
  after['outputs'][0, 2063] = np.float32(.0001)
  peaks = compare(before, after)
  assert peaks['outputs'] == pytest.approx(.0001)
  with pytest.raises(ValueError):
    compare(before, dict(reversed(list(after.items()))))
  before['outputs'][0, 2063] = after['outputs'][0, 2063] = np.nan
  with pytest.raises(ValueError):
    compare(before, after)
