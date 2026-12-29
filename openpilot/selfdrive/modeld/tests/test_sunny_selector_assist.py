import hashlib
from io import BytesIO

import numpy as np
import pytest

from openpilot.common import sunny_models as sunny


def test_choices_keep_named_aliases_and_freeze_boot(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  small = [k for k,v in sunny.catalog().items() if not v['big']]
  big = [k for k,v in sunny.catalog().items() if v['big']]
  assert (len(small), len(big)) == (82, 32)
  assert len({v['sha256'] for v in sunny.catalog().values()}) == 106
  sunny.save('small', small[0])
  sunny.save('big', big[-1])
  sunny.freeze_boot()
  sunny.save('small', small[-1])
  sunny.save('assistant', True)
  sunny.freeze_boot()
  assert sunny.key_for(False, True) == small[0] and sunny.key_for(True, True) == big[-1]
  assert sunny.key_for(False) == small[-1] and not sunny.prefs(True).get('assistant')
  with pytest.raises(ValueError):
    sunny.select(False, small[-1], lambda:False)


@pytest.mark.parametrize('tw', (sunny.ETCW_TW, sunny.ETCW_DUAL, sunny.ETCW_FOVEATED, sunny.ETCW_COMPACT))
def test_tw_owns_its_runtime_identity_and_reuses_etcw_download(tmp_path, monkeypatch, tw):
  from openpilot.selfdrive.modeld import model_downloads
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  assert sunny.catalog()[tw]['big'] and sunny.catalog()[tw]['weight_key'] == sunny.ETCW
  assert 'source_key' not in sunny.catalog()[tw]
  assert sunny.model_file(tw) == sunny.model_file(sunny.ETCW)
  group, = [g for g in model_downloads._groups() if tw in dict(g)]
  assert group[0][0] == sunny.ETCW
  assert set(dict(group)) == {sunny.ETCW, sunny.ETCW_CHOICE, sunny.ETCW_TW, sunny.ETCW_DUAL, sunny.ETCW_FOVEATED, sunny.ETCW_COMPACT}
  with pytest.raises(ValueError):
    sunny.choose_model(True, tw, lambda: False)
  with pytest.raises(ValueError):
    sunny.choose_model(False, tw, lambda: True)
  monkeypatch.setattr(sunny, 'prepare_catalog_model', lambda *args: None)
  sunny.choose_model(True, tw, lambda: True)
  sunny.freeze_boot()
  assert sunny.key_for(True, True) == tw
  sunny.choose_model(True, sunny.ETCW, lambda: True)
  assert sunny.key_for(True) == sunny.ETCW and sunny.key_for(True, True) == tw
  assert tw in model_downloads._protected()


def test_versioned_external_choice_keeps_verified_source_and_independent_selection(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  key = sunny.ETCW_CHOICE
  catalog = sunny.catalog()
  source = catalog[sunny.ETCW]
  alias = catalog[key]
  assert key == f'{sunny.ETCW}-r{sunny.ETCW_REVISION}' and key != sunny.LAT2V
  assert sunny.versioned_label('Example (Maker)', 3) == 'Example-3(Maker)'
  assert alias == {**source, 'source_key': sunny.ETCW, 'name': sunny.versioned_label(sunny.LAT2V_NAME, sunny.ETCW_REVISION)}
  assert [(big, name) for big, item, name in sunny.model_items() if item == key] == [(True, alias['name'])]
  assert sunny.model_file(key) == sunny.model_file(sunny.ETCW)
  with pytest.raises(ValueError, match='Park'):
    sunny.choose_model(True, key, lambda: False)
  with pytest.raises(ValueError, match='Park'):
    sunny.choose_model(False, key, lambda: True)

  # Exercise the real verified installer against a previously installed model with small fixture bytes.
  payload = b'test driving graph'
  sha = hashlib.sha256(payload).hexdigest()
  entries = {**catalog, key: {**alias, 'sha256': sha}, sunny.ETCW: {**source, 'sha256': sha}}
  monkeypatch.setattr(sunny, 'catalog', lambda: entries)
  (sunny.runtime() / 'tinygrad').mkdir(parents=True)
  (sunny.runtime() / 'tinygrad/__init__.py').touch()
  warp = 'big_driving_warp_1344x760_tinygrad.pkl'
  sunny.warp_directory().mkdir()
  (sunny.warp_directory() / warp).write_bytes(b'warp')
  monkeypatch.setattr(sunny, 'WARPS', {warp: (hashlib.sha256(b'warp').hexdigest(), 4)})
  downloads = []

  def corrupt_download(url, **kwargs):
    downloads.append(url)
    content = BytesIO(b'wrong')
    content.headers = {}
    return content

  monkeypatch.setattr(sunny.urllib.request, 'urlopen', corrupt_download)
  path = sunny.model_file(sunny.ETCW)
  path.write_bytes(b'damaged cache')
  with pytest.raises(ValueError, match='verification failed'):
    sunny.choose_model(True, key, lambda: True)
  assert sunny.key_for(True) is None and path.read_bytes() == b'damaged cache'
  path.write_bytes(payload)
  sunny.choose_model(True, key, lambda: True)
  sunny.freeze_boot()
  assert sunny.key_for(True) == sunny.key_for(True, boot=True) == key
  assert sunny.lat2v_request() == {}
  sunny.choose_model(True, sunny.ETCW, lambda: True)
  assert sunny.key_for(True) == sunny.ETCW and sunny.key_for(True, boot=True) == key
  assert downloads == [source['url']]


def test_bad_download_does_not_replace_cache(tmp_path):
  src, dst = tmp_path/'payload', tmp_path/'cache'
  src.write_bytes(b'new')
  dst.write_bytes(b'old')
  sha = hashlib.sha256(b'new').hexdigest()
  with pytest.raises(ValueError):
    sunny.download(src.as_uri(), '0'*64, dst, lambda:True, 3)
  assert dst.read_bytes() == b'old'
  with pytest.raises(ValueError):
    sunny.download(src.as_uri(), sha, dst, lambda:False, 3)
  sunny.download(src.as_uri(), sha, dst, lambda:True, 3)
  assert dst.read_bytes() == b'new'


@pytest.mark.parametrize('known_size', [True, False])
def test_download_counts_received_chunks_and_verifies_before_publication(tmp_path, monkeypatch, known_size):
  payload = b'a' * (1 << 20) + b'end'
  source = BytesIO(payload)
  source.headers = {'Content-Length': str(len(payload))} if known_size else {}
  monkeypatch.setattr(sunny.urllib.request, 'urlopen', lambda *_, **__: source)
  dst = tmp_path/'weights'
  records = []
  def progress(*row):
    assert not dst.exists()
    records.append(row)
  sunny.download('https://example.invalid', hashlib.sha256(payload).hexdigest(), dst, lambda: True, 2 << 20, progress)
  total = len(payload) if known_size else None
  assert [r[2:] for r in records if r[0] == 'downloading'] == [(0, total), (1 << 20, total), (len(payload), total)]
  assert records[-1][:2] == ('verifying', 'weights')
  assert dst.read_bytes() == payload


def test_primary_migrates_previous_role_without_changing_catalog_selections(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  assert not sunny.internal_primary()
  sunny.save('assistant', True)
  sunny.freeze_boot()
  assert sunny.internal_primary(boot=True)
  sunny.save('primary', 'auto')
  assert not sunny.internal_primary() and sunny.internal_primary(boot=True)
  sunny.save('primary', 'internal')
  assert sunny.internal_primary()


def test_legacy_pedal_and_disengagement_layouts_are_distinct():
  from openpilot.selfdrive.modeld.fill_model_msg import LegacyMeta, Meta
  a=np.arange(55)
  assert a[LegacyMeta.HARD_BRAKE_5].tolist() == [6,13,20,27,34]
  assert a[LegacyMeta.GAS_PRESS].tolist() == [7,14,21,28,35]
  assert not hasattr(LegacyMeta, 'BRAKE_PRESS')
  assert a[Meta.HARD_BRAKE_5].tolist() == [6,12,18,24,30]


def test_lat2v3_is_independent_and_requires_complete_verified_download(tmp_path, monkeypatch):
  from openpilot.selfdrive.modeld import model_downloads
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  key = sunny.LAT2V_3
  entry = sunny.catalog()[key]
  assert key == 'lat2v-3' and sunny.is_etcw(key) and entry['big']
  assert 'source_key' not in entry and 'weight_key' not in entry
  assert entry['name'].startswith('lat2v-3 ') and 'Experimental' in entry['name']
  assert entry['url'].endswith('/lat2v-3-gfx1200-r1/lat2v-3-gfx1200.pkl')
  assert entry['size'] == 798321283
  assert sunny.model_file(key) != sunny.model_file(sunny.ETCW_CHOICE)
  assert [g for g in model_downloads._groups() if key in dict(g)] == [[(key, entry['name'])]]
  assert sunny.key_for(True) is None
  sunny.save('big', sunny.ETCW_CHOICE)
  sunny.freeze_boot()
  original = sunny.model_file(sunny.ETCW)
  original.write_bytes(b'previous')
  with pytest.raises(ValueError, match='Park'):
    sunny.choose_model(True, key, lambda: False)
  with pytest.raises(ValueError, match='Park'):
    sunny.choose_model(False, key, lambda: True)
  payload = b'new test artifact'
  entries = {**sunny.catalog(), key: {**entry, 'sha256': hashlib.sha256(payload).hexdigest(), 'size': len(payload)}}
  monkeypatch.setattr(sunny, 'catalog', lambda: entries)
  monkeypatch.setattr(sunny, 'install_runtime', lambda *args: None)
  monkeypatch.setattr(sunny, 'WARPS', {})
  chunks = iter((payload[:-1], b'x' * len(payload), payload))
  monkeypatch.setattr(sunny.urllib.request, 'urlopen', lambda *args, **kw: BytesIO(next(chunks)))
  for error in ('Incomplete', 'verification failed'):
    with pytest.raises(ValueError, match=error):
      sunny.choose_model(True, key, lambda: True)
    assert not sunny.model_file(key).exists() and sunny.key_for(True) == sunny.ETCW_CHOICE
  sunny.choose_model(True, key, lambda: True)
  assert sunny.key_for(True) == key and sunny.key_for(True, boot=True) == sunny.ETCW_CHOICE
  assert sunny.model_file(key).read_bytes() == payload and original.read_bytes() == b'previous'
  assert key in model_downloads._protected()
