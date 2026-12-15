import io
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

from openpilot.common import sunny_models as sunny
from openpilot.selfdrive.ui.lib import fusion_preview as preview


@pytest.fixture
def menu(monkeypatch):
  monkeypatch.setitem(sys.modules, 'openpilot.system.ui.lib.multilang', SimpleNamespace(tr=str))
  from openpilot.selfdrive.ui.lib import model_choices
  monkeypatch.setattr(model_choices, 'tr', str)
  flags = {'IsOffroad'}
  choices = model_choices.ModelChoices(lambda: 'IsOffroad' in flags, SimpleNamespace(get_bool=flags.__contains__))
  callbacks = []
  monkeypatch.setattr(model_choices, 'threading', SimpleNamespace(
    Thread=lambda target, **kw: SimpleNamespace(start=lambda: callbacks.append(target))))
  monkeypatch.setattr(sunny, 'choose_model', lambda *a, **kw: pytest.fail('must never select a driving model'))
  return choices, flags, callbacks


def test_discovery(menu):
  choices, _, _ = menu
  keys = [key for _, key, _ in choices.items]
  assert keys.count(preview.KEY) == 1
  assert keys.index(preview.KEY) == keys.index(sunny.ETCW_DUAL) + 1
  assert preview.KEY not in sunny.catalog()
  assert choices.category(True, preview.KEY) == 'Offline only'
  assert choices.category(True, sunny.ETCW_DUAL) == 'External'
  assert choices.category(False, 'cd210') == 'Internal'
  choices.set_query(' fusion TW ')
  assert choices.visible_models == {(True, preview.KEY)}
  for visible in (False, False, True, True):
    choices.next_group()
    assert choices.includes(True, preview.KEY) == visible
  choices.managing = True
  choices.set_query('')
  assert not choices.can_choose(preview.KEY) and not choices.includes(True, preview.KEY)


def test_verify_without_changing_selection(menu, monkeypatch):
  choices, flags, callbacks = menu
  choices.pending = choices.active = ('cd210', sunny.ETCW_DUAL)
  for flag in ('IsOnroad', 'IsEngaged'):
    flags.add(flag)
    choices.choose(True, preview.KEY)
    assert not callbacks and choices.status(True, preview.KEY) == 'Park to test'
    flags.remove(flag)
  def fail(parked):
    raise OSError
  monkeypatch.setattr(preview, 'check', fail)
  choices.choose(True, preview.KEY)
  choices.choose(True, preview.KEY)
  assert len(callbacks) == 1
  assert choices.status(True, preview.KEY) == 'Checking coefficients'
  callbacks.pop()()
  assert not choices.busy and choices.status(True, preview.KEY).startswith('Download failed')
  monkeypatch.setattr(preview, 'check', lambda parked: None)
  choices.choose(True, preview.KEY)
  callbacks.pop()()
  assert choices.status(True, preview.KEY) == 'Coefficients OK'
  assert not choices.busy and choices.pending == choices.active == ('cd210', sunny.ETCW_DUAL)


def test_reject_unknown_artifact_and_loss_of_parking(monkeypatch):
  with pytest.raises(ValueError, match='incorrect release'):
    preview.verify(b'wrong')
  with pytest.raises(ValueError, match='offroad'):
    preview.check(lambda: False)
  monkeypatch.setattr(preview.urllib.request, 'urlopen', lambda *a, **kw: io.BytesIO(b'0' * 7597))
  parked = iter((True, False))
  with pytest.raises(ValueError, match='interrupted'):
    preview.check(lambda: next(parked))


@pytest.mark.skipif(not os.getenv('FUSION_V2_ZIP'), reason='requires the release asset')
def test_release_asset():
  preview.verify(Path(os.environ['FUSION_V2_ZIP']).read_bytes())


def test_fidx_offroad_only(menu):
  choices, flags, _ = menu
  data = {'ModelFidx': 6}
  choices.params.get = lambda key, return_default: data[key]
  choices.params.put = lambda key, val, block: data.update({key: val})
  assert choices.fidx_label() == '6 s'
  for key in ('IsEngaged', 'IsOnroad'):
    flags.add(key)
    choices.next_fidx()
    assert data['ModelFidx'] == 6
    flags.remove(key)
  choices.next_fidx()
  assert choices.fidx_label() == '1 s'
  assert (True, sunny.ETCW_FOVEATED, sunny.catalog()[sunny.ETCW_FOVEATED]['name']) in choices.items
