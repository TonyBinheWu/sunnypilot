import json
import sys
from pathlib import Path
from types import SimpleNamespace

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
  monkeypatch.setitem(sys.modules, 'transformers', SimpleNamespace(__version__=version))
  monkeypatch.setitem(sys.modules, 'alpamayo2_edge.config', SimpleNamespace(build_alpamayo2_edge_tokenizer=lambda path: (marker, path)))
  monkeypatch.setitem(sys.modules, 'alpamayo2_edge.helper', SimpleNamespace(get_processor=lambda tokenizer, cfg: (tokenizer, cfg)))
  assert inputs.checkpoint_processor(tmp_path, config) == ((marker, str(tmp_path)), config)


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
      inputs.checkpoint_processor(tmp_path, None)
  else:
    (image_part, tokenizer_part, video_part), opts, kwargs = inputs.checkpoint_processor(tmp_path, None)
    assert (image_part, video_part) == (('image', tmp_path), ('video', tmp_path))
    assert tokenizer_part.pad_token_id == 0 and opts == settings and kwargs == {'chat_template': template}
    assert checked == ['<i0>', '<i1000>', '<i3999>']
  assert calls == [dict(tokenizer_file=str(tmp_path/'tokenizer.json'), name_or_path=str(tmp_path), padding_side='left',
                        processor_class='Cosmos3EdgeProcessor', pad_token='<unk>')]
