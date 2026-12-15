import os
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from . import parked_dual as pd


def test_projection_checks_both_actions():
  w = np.zeros((2, 512), np.float32)
  w[:, 0] = [1, 2]
  x = np.ones(512, np.float16)
  base = np.array([.5, -.5], np.float16)
  original = np.array([1.5, 1.5], np.float32)
  bias = np.zeros(2, np.float32)
  args = w, bias, w[0]
  assert pd.projection(*args, x, base, original) == (.5, 0.)
  for bad in (x[:-1], x.astype(np.float32)):
    with pytest.raises(ValueError, match='tap'):
      pd.projection(*args, bad, base, original)
  for bad in ([0., 1.5], [1.5, 0.], [np.nan, 1.5]):
    with pytest.raises(ValueError, match='mismatch'):
      pd.projection(*args, x, base, np.array(bad))


def test_reject_unknown_row_and_unverified_timing(tmp_path):
  path = tmp_path / 'bad.npy'
  np.save(path, np.zeros(512, np.float16))
  with pytest.raises(ValueError, match='wrong research'):
    pd.read_row(path)
  assert pd.summarize([20.] * (pd.COUNT - 1) + [51.])['over_50ms'] == 1
  for sample in ([], [np.nan] * pd.COUNT, [0.] * pd.COUNT):
    with pytest.raises(ValueError, match='timings'):
      pd.summarize(sample)


def test_session_must_stay_parked_and_idle():
  engine = object.__new__(pd.ParkedEngine)
  engine.mode = 'offroad'
  engine.parked = lambda *a, **kw: True
  engine.params = NS(get_bool=lambda key: False)
  engine.check_parking()
  for busy in ('UsbGpuLoading', 'UsbGpuActive', None):
    engine.params.get_bool = lambda key, name=busy: key == name
    if not busy:
      engine.parked = lambda *a, **kw: False
    with pytest.raises(RuntimeError, match='parked session'):
      engine.check_parking()


def test_measure_aborts_on_guard_failure(monkeypatch):
  checks = iter([True, False])
  def check():
    if not next(checks):
      raise RuntimeError('guard stopped')
  monkeypatch.setattr(pd, 'synthetic', lambda: iter([None]))
  engine = NS(reset=lambda _: None, check=check, step=lambda *_: {'action': [[0., 0.]]})
  with pytest.raises(RuntimeError, match='guard stopped'):
    pd.measure(engine)


@pytest.mark.skipif(not os.getenv('ETCW_REFERENCE'), reason='requires private CPU parity fixture')
def test_real_cpu_reference():
  result = pd.audit(Path(os.environ['ETCW_MODEL']), Path(os.environ['ETCW_ROW']), Path(os.environ['ETCW_REFERENCE']))
  assert result['baseline'] == -1.140625 and result['candidate'] == -1.0517578125
  assert not result['driving_validated'] and not result['hardware_inference']
