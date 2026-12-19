import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from openpilot.selfdrive.alpamayo import inputs


@pytest.mark.parametrize('change', [None, 'tokenizer.json', 'chat_template.jinja', 'extra', 'missing'])
def test_checked_processor_artifacts(tmp_path, monkeypatch, change):
  release = json.loads(Path(inputs.__file__).with_name('release.json').read_text())
  expected = {key.split('/', 1)[1]: record['sha256'] for key, record in release['files'].items() if key.startswith('checkpoint/')}
  for name in expected:
    (tmp_path/name).touch()
  if change == 'extra':
    (tmp_path/'special_tokens_map.json').touch()
  elif change == 'missing':
    (tmp_path/'processor_config.json').unlink()
  monkeypatch.setattr(inputs, 'sha', lambda path: 'changed' if path.name == change else expected[path.name])
  assert inputs.pinned_processor_inputs(tmp_path) is (change is None)


@pytest.mark.parametrize('version, matches', [('5.17.0', False), ('5.18.0', True)])
def test_other_processors_use_original_nvidia_loader(tmp_path, monkeypatch, version, matches):
  marker = object()
  config = SimpleNamespace(_name_or_path=str(tmp_path))
  monkeypatch.setattr(inputs, 'pinned_processor_inputs', lambda root: matches)
  monkeypatch.setattr(inputs.metadata, 'version', lambda _: version)
  monkeypatch.setitem(sys.modules, 'alpamayo2_edge.config', SimpleNamespace(build_alpamayo2_edge_tokenizer=lambda path: (marker, path)))
  monkeypatch.setitem(sys.modules, 'alpamayo2_edge.helper', SimpleNamespace(get_processor=lambda tokenizer, cfg: (tokenizer, cfg)))
  assert not inputs.supports_prepared_inputs(tmp_path)
  assert inputs.checkpoint_processor(tmp_path, config, None) == ((marker, str(tmp_path)), config)


@pytest.mark.parametrize('missing', [None, '<i0>', '<i1000>', '<i3999>', 'pad'])
def test_single_saved_tokenizer_keeps_ids_and_original_image_video_processors(tmp_path, monkeypatch, missing):
  config = {'tokenizer_class': 'TokenizersBackend', 'processor_class': 'Cosmos3EdgeProcessor', 'pad_token': '<unk>'}
  (tmp_path/'tokenizer_config.json').write_text(json.dumps(config))
  calls, checked = [], []
  def token_id(name):
    checked.append(name)
    return None if name == missing else 0  # ID zero is valid.
  def tokenizer(**kwargs):
    calls.append(kwargs)
    return SimpleNamespace(pad_token_id=None if missing == 'pad' else 0, backend_tokenizer=SimpleNamespace(token_to_id=token_id))
  image = SimpleNamespace(from_pretrained=lambda root: ('image', root))
  video = SimpleNamespace(from_pretrained=lambda root: ('video', root))
  monkeypatch.setattr(inputs, 'pinned_processor_inputs', lambda root: True)
  monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(__version__='5.17.0', AutoImageProcessor=image, AutoVideoProcessor=video,
                                                                   TokenizersBackend=tokenizer))
  settings, template = {'processor_class': 'Cosmos3EdgeProcessor'}, 'checkpoint chat template'
  processor = SimpleNamespace(get_processor_dict=lambda root: (settings, {'chat_template': template}),
                              from_args_and_dict=lambda parts, opts, **kw: (parts, opts, kw))
  monkeypatch.setitem(sys.modules, 'transformers.models.cosmos3_edge.processing_cosmos3_edge', SimpleNamespace(Cosmos3EdgeProcessor=processor))
  if missing:
    with pytest.raises(ValueError, match='required trajectory token|pad_token_id'):
      inputs.saved_tokenizer(tmp_path)
  else:
    (image_part, tokenizer_part, video_part), opts, kwargs = inputs.checkpoint_processor(tmp_path, None, inputs.saved_tokenizer(tmp_path))
    assert (image_part, video_part) == (('image', tmp_path), ('video', tmp_path))
    assert tokenizer_part.pad_token_id == 0 and opts == settings and kwargs == {'chat_template': template}
    assert checked == ['<i0>', '<i1000>', '<i3999>']
  assert calls == [dict(tokenizer_file=str(tmp_path/'tokenizer.json'), name_or_path=str(tmp_path), padding_side='left',
                        processor_class='Cosmos3EdgeProcessor', pad_token='<unk>')]


@pytest.mark.parametrize('outcome', ['claim', 'error', 'unclaimed'])
def test_cpu_assets_are_one_shot_per_config_even_for_the_same_path(tmp_path, monkeypatch, outcome):
  from concurrent.futures import ThreadPoolExecutor
  from contextlib import nullcontext
  events = []
  def assets(root, pinned):
    events.append(('load', id(root), pinned))
    return object(), SimpleNamespace(tokenizer=object()), object()
  monkeypatch.setattr(inputs, 'load_input_assets', assets)
  monkeypatch.setattr(inputs, 'supports_prepared_inputs', lambda _: False)
  monkeypatch.setattr(inputs, 'trim_startup_heap', lambda: events.append('trim'))
  ctx = nullcontext() if outcome == 'claim' else pytest.raises(RuntimeError, match='unclaimed|did not claim|early failure')
  with ctx, inputs.prepared_input_assets(tmp_path):
    assert events == [('load', id(tmp_path), True), 'trim']
    other = Path(str(tmp_path))
    assert other == tmp_path and other is not tmp_path
    independent = inputs.InputAdapter(other)
    if outcome == 'error':
      raise RuntimeError('early failure')
    if outcome == 'claim':
      with ThreadPoolExecutor(max_workers=1) as worker:
        claimed = worker.submit(inputs.InputAdapter, tmp_path).result()
      assert claimed.tokenizer is not independent.tokenizer
      assert len(events) == 3  # the real loader thread reused the staged CPU assets
  assert id(tmp_path) not in inputs._prepared_inputs


def test_pinned_cpu_inputs_precede_first_gpu_access(tmp_path, monkeypatch):
  from openpilot.selfdrive.modeld import compute_coordinator as coord
  monkeypatch.setattr(coord, 'owner', coord.GpuOwner())
  monkeypatch.setattr(coord, 'OWNER', tmp_path/'owner')
  monkeypatch.setattr(coord, 'POWER_TRIP', tmp_path/'trip')
  from openpilot.selfdrive.alpamayo import inference, runtime, selected
  from openpilot.selfdrive.alpamayo.selected import runtime as frozen
  events = []
  config = {'cache': str(tmp_path), 'inference': dict(checkpoint=tmp_path, fp8_cache=tmp_path, prefill_calibration=tmp_path,
                                                     initial_noise=tmp_path/'noise.npy')}
  np.save(config['inference']['initial_noise'], np.zeros((1, 64, 2), dtype=np.float32))
  monkeypatch.setattr(inputs, 'supports_prepared_inputs', lambda root: True)
  monkeypatch.setattr(frozen, 'environment', lambda *_: events.append('environment'))
  monkeypatch.setattr(inference, 'verify_nvidia_source', lambda: events.append('verify'))
  monkeypatch.setitem(sys.modules, 'tinygrad', None)
  monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(set_num_threads=lambda n: events.append(('threads', n))))
  def cpu_assets(root, pinned):
    assert root == tmp_path and pinned
    events.append('cpu')
    return object(), SimpleNamespace(tokenizer=object()), object()
  monkeypatch.setattr(inputs, 'load_input_assets', cpu_assets)
  monkeypatch.setattr(inputs, 'trim_startup_heap', lambda: events.append('trim'))
  def gpu_adapter(chosen):
    assert isinstance(chosen, frozen.Config)
    events.append('gpu')
    inputs.InputAdapter(chosen.checkpoint)
    return SimpleNamespace(manifest={'arch': 'gfx1200', 'fp8_weights_sha256': 'd'*64})
  monkeypatch.setattr(selected, 'ShadowAdapter', gpu_adapter)
  runtime.load_adapter(config)
  assert events == ['environment', 'verify', ('threads', 2), 'cpu', 'trim', 'gpu']
