from types import SimpleNamespace

import numpy as np
import pytest

from . import distill


def training():
  return [{'split': 'development', 'kind': kind, 'x': np.ones((40, 512)), 'y': np.full(40, .6),
           'pred': np.tile([0., .5], (40, 1))} for kind in distill.scenes.SCENES]


def test_fit_changes_only_copy_with_bounded_norm():
  rows = training()
  rows[0]['pred'][:, 1] = -2.
  original = np.full(512, .002, dtype=np.float16)
  new, n = distill.fit(rows, original)
  assert n == 80 and np.all(original == np.float16(.002))
  assert new.dtype == np.float16 and np.all(new > original)
  assert np.linalg.norm((new-original).astype(float)) <= .251*np.linalg.norm(original.astype(float))


@pytest.mark.parametrize('key,value', [('split', 'validation'), ('kind', 'unknown'), ('x', np.full((40, 512), np.nan)),
                                       ('y', np.zeros(41)), ('pred', np.zeros((40, 3)))])
def test_training_rejects_wrong_records(key, value):
  rows = training()
  rows[0][key] = value
  with pytest.raises(ValueError):
    distill.fit(rows, np.ones(512))


def test_teacher_must_offer_improvement():
  rows = training()
  for row in rows:
    row['pred'][:, 1] = -1.
  with pytest.raises(ValueError, match='teacher signal'):
    distill.fit(rows, np.ones(512))


def test_reject_changed_longitudinal_reference_or_other_model_outputs(tmp_path, monkeypatch):
  monkeypatch.setattr(distill, 'Probe', lambda *_: SimpleNamespace())
  data = {'unchanged': 'original', 'y': np.ones(40), 'pred': np.ones((40, 2))}
  np.savez(tmp_path/'0.npz', split='validation', kind='junction', **data)
  clips = [(None, None, 'junction', 'validation', 132)]
  for key, value, msg in [('unchanged', 'changed', 'non-longitudinal'), ('y', np.zeros(40), 'mismatch')]:
    monkeypatch.setattr(distill, 'clip', lambda *_, k=key, v=value: {**data, k: v})
    with pytest.raises(ValueError, match=msg):
      distill.evaluate(tmp_path, clips)


def test_low_speed_coverage_does_not_treat_empty_or_rear_tracks_as_front_targets():
  from .radar_coverage import coverage

  def car(stamp, gear='drive', valid=True):
    state = SimpleNamespace(canValid=True, canTimeout=False, gearShifter=gear, vEgo=1.)
    return SimpleNamespace(logMonoTime=stamp, which=lambda: 'carState', valid=valid, carState=state)

  def tracks(stamp, distances, valid=True):
    points = [SimpleNamespace(dRel=d, yRel=.5, vRel=0., aRel=0.) for d in distances]
    msg = SimpleNamespace(points=points, errors=SimpleNamespace(to_dict=dict))
    return SimpleNamespace(logMonoTime=stamp, which=lambda: 'liveTracks', valid=valid, liveTracks=msg)

  result = coverage([car(1), tracks(2, []), tracks(3, [-2]), tracks(4, [1]), tracks(5, [2], False),
                     car(6, valid=False), tracks(7, [1]), car(8, 'reverse'), tracks(9, [1]), car(10), tracks(200_000_000, [1])])
  assert [result[k] for k in ('low_messages', 'low_valid', 'low_with_points', 'low_packable')] == [4, 3, 2, 1]
  assert result['ambiguous_params'] == 1
