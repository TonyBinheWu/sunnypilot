import json
import os
from pathlib import Path

import numpy as np
import pytest

from openpilot.sunnypilot.modeld_v2.helpers import read_parts
from . import fusion as f, fusion_replay as fr


def test_consensus_preserves_baseline_on_opposite_or_worse_advice():
  x = np.zeros(40)
  y = np.ones(40)
  teachers = np.tile([.5, 1., -1.], (40, 1))
  np.testing.assert_array_equal(f.agree(x, teachers, y), .5)
  np.testing.assert_array_equal(f.agree(x, -abs(teachers), y), 0.)
  np.testing.assert_array_equal(f.agree(x, teachers[:, :1], y), .5)
  teachers[1, 0] = np.nan
  with pytest.raises(ValueError, match='invalid paired'):
    f.agree(x, teachers, y)


def test_training_rejects_duplicate_and_overlapping_sources(tmp_path):
  clips = [(None, 'same', 'junction', role, 200) for role in f.scenes.SPLITS]
  with pytest.raises(ValueError, match='overlapping'):
    f.train(None, clips, tmp_path, ['cheddar'])
  for names in ([], ['cheddar', 'cheddar'], ['unknown']):
    with pytest.raises(ValueError, match='teacher set'):
      f.train(None, clips, tmp_path, names)


def test_parked_input_timeline_and_id():
  data = np.zeros(fr.N, fr.FRAME)
  data['stamp'] = (np.arange(fr.N)+1) * 50_000_000
  data['delay'] = .875
  fr.validate(data)
  identity = fr.identity(data)
  data['image'][0, 0, 0, 0, 0] = 1
  assert fr.identity(data) != identity
  data['stamp'][1] = data['stamp'][0]
  with pytest.raises(ValueError, match='timeline'):
    fr.validate(data)
  with pytest.raises(ValueError, match='sequence'):
    fr.validate(data[:-1])


def test_import_matches_model_frame_signature_and_anchor(tmp_path, monkeypatch):
  seq = np.zeros(2, fr.FRAME)
  monkeypatch.setattr(fr, 'sequence', lambda _, **kwargs: seq)
  path = tmp_path/'output.json'
  record = {'actions': [[0., 1.]]*40, 'teacher': 'fidx', 'anchor': 3, 'model': fr.sha('fidx'), 'frames': fr.N, 'sequence': fr.identity(seq)}
  dest = tmp_path/'captured.npz'
  for invalid in [{'anchor': 4}, {'sequence': 'other'}, {'teacher': 'kronos'}, {'frames': 10}, {'model': 'other'},
                  {'actions': [[1., 2.]]}, {'actions': [[np.nan, 0.]]*40}]:
    path.write_text(json.dumps(record | invalid))
    with pytest.raises(ValueError, match='result mismatch'):
      fr.import_capture(None, 'fidx', path, dest)
    assert not dest.exists()
  path.write_text(json.dumps(record))
  fr.import_capture(None, 'fidx', path, dest)
  with np.load(dest) as stored:
    np.testing.assert_array_equal(stored['counts'], [0, 0])
    np.testing.assert_array_equal(stored['actions'], record['actions'])


@pytest.mark.parametrize('name', fr.NAMES)
def test_parking_guard_on_desktop(name, monkeypatch):
  monkeypatch.setattr(fr.device_inference, 'PHYSICAL', False)
  with pytest.raises(RuntimeError, match='parked hardware'):
    fr.Parked(name)


@pytest.mark.skipif(not os.getenv('FUSION_FILES'), reason='requires original compiled teachers')
@pytest.mark.parametrize('name,index', [('fidx', 876), ('kronos', 935), ('cheddar', 910)])
def test_compiled_model_contracts(name, index):
  path = Path(os.environ['FUSION_FILES'])/f'{index}.pkl'
  assert f.sunny_models.digest(path) == fr.sha(name)
  parts, extra = read_parts(str(path))
  reference, packet = f.packet_ref(parts)
  assert packet.shape[0] == 1 and np.isfinite(packet[:, 2062:2064]).all()
  current = fr.inputs(np.zeros(1, fr.FRAME)[0], 'kronos' if name == 'cheddar' else name)
  if name == 'cheddar':
    current['speed_limit'] = np.zeros(1, np.float32)
  assert set(current) == {k for k in reference if not k.startswith('state_')}
  for key, value in current.items():
    assert value.shape == reference[key].shape and value.dtype == reference[key].dtype
  assert {k for k in reference if k.startswith('state_')} == {
    k.removeprefix('next_') for k in extra['output_specs'] if k.startswith('next_')}
  if name == 'fidx':
    assert current['fidx'].item() == 3 and 'speed_limit' not in current


def test_capture_uses_independent_history_and_aborts_on_lost_park(monkeypatch):
  monkeypatch.setattr(fr, 'N', 4)
  monkeypatch.setattr(fr.scenes, 'WARMUP', 2)
  monkeypatch.setattr(fr.time, 'sleep', lambda _: None)
  monkeypatch.setattr(fr, '_offroad', lambda: None)
  frames = np.zeros(fr.N, fr.FRAME)
  frames['stamp'] = (np.arange(fr.N)+1)*50_000_000
  frames['delay'] = .875
  calls = []

  class Tensor:
    def __init__(self, value, device):
      self.value = value

    def realize(self):
      return self

    def numpy(self):
      return self.value

  def infer(*, state_q, output_buffers, **current):
    assert current['fidx'].numpy().item() == 3
    calls.append(state_q.value.item())
    output_buffers['next_state_q'].value[:] = state_q.value+1
    output_buffers['outputs'].value[0, 2062:2064] = state_q.value

  runner = object.__new__(fr.Parked)
  runner.name, runner.tensor, runner.backend = 'fidx', Tensor, 'AMD'
  runner.params = type('Params', (), {'get_bool': lambda self, k: False})()
  runner.mode, runner.guard = 'offroad', None
  runner.parked = lambda *args, **kwargs: True
  runner.model = {'output_specs': {'outputs': ((1, 2580), np.float32, None), 'next_state_q': ((1,), np.float32, None)}, 'run': infer}
  for _ in range(2):
    assert runner.run(frames)['actions'] == [[2., 2.], [3., 3.]]
    assert calls == [0, 1, 2, 3]
    calls.clear()
  runner.parked = lambda *args, **kwargs: len(calls) < 2
  with pytest.raises(RuntimeError, match='parked session'):
    runner.run(frames)
  assert calls == [0, 1]


def paired_fixture(monkeypatch):
  monkeypatch.setattr(fr, 'N', 4)
  monkeypatch.setattr(fr.scenes, 'WARMUP', 2)
  monkeypatch.setattr(fr.scenes, 'COUNT', 2)
  data = np.zeros(fr.N, fr.FRAME)
  data['stamp'] = (np.arange(fr.N)+1)*50_000_000
  data['delay'] = .875
  data['context'][:, 0, :2] = [.5, 1.]
  data['context'][:, 0, 2:7] = [.2, -.1, .1, .1, 1.]

  class Fake:
    name = 'kronos'

    def check(self):
      pass

    def run(self, sequence, *, audit=False):
      value = int(sequence['context'][0, 0, 6])
      assert sequence['context'][0, 0, :2].tolist() == [.5, 1.]
      assert audit
      return {'teacher': 'kronos', 'model': fr.sha('kronos'), 'sequence': fr.identity(sequence),
              'actions': [[0., value], [0., 0.]], 'frames': fr.N, 'anchor': None}

  return data, Fake()


def test_paired_replay_binds_both_hashes_to_one_clip(monkeypatch):
  from . import radar_ab
  data, runner = paired_fixture(monkeypatch)
  digest = fr.identity(data)
  rec = fr.paired_capture(runner, data, audit=True)
  truth = np.array([1., 0.])
  entry = radar_ab.compare(data, rec, truth)
  assert entry['changed'] == [0, 1]
  assert entry['mae'] == [0., .5]
  assert entry['with_radar'] == 2
  assert fr.identity(data) == digest
  rec['without_radar']['sequence'] = digest
  with pytest.raises(ValueError, match='mismatch'):
    radar_ab.compare(data, rec, truth)
  assert fr.identity(data) == digest


def test_mask_restores_on_abort_and_rejects_missing_radar(monkeypatch):
  data, runner = paired_fixture(monkeypatch)
  digest = fr.identity(data)
  with pytest.raises(RuntimeError, match='park'):
    with fr.masked_radar(data):
      assert not data['context'][:, :, 2:].any()
      raise RuntimeError('park')
  assert fr.identity(data) == digest
  data['context'][:, :, 2:] = 0
  with pytest.raises(ValueError, match='radar data'):
    fr.paired_capture(runner, data)
  runner.name = 'fidx'
  with pytest.raises(ValueError, match='Kronos'):
    fr.paired_capture(runner, data)


def test_identical_predictions_are_not_improvement(monkeypatch):
  from . import radar_ab
  data, runner = paired_fixture(monkeypatch)
  rec = fr.paired_capture(runner, data, audit=True)
  rec['without_radar']['actions'] = rec['actions']
  result = radar_ab.compare(data, rec, np.array([.2, .4]))
  report = radar_ab.summarize({'validation': [result, result]}, True)
  assert report['driving_validated'] is False
  assert report['results']['validation']['changed'] == [0, 0]
  assert report['results']['validation']['frames'] == 4
  assert report['results']['validation']['mae'][0] == report['results']['validation']['mae'][1]
