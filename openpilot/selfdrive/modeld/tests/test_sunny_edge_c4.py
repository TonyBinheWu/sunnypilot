import hashlib
from io import BytesIO
from types import SimpleNamespace
import zipfile

import pytest

from openpilot.common import sunny_models as sunny
from openpilot.selfdrive.alpamayo import edge_c4 as edge, install
from openpilot.selfdrive.modeld import lat2v_installer, model_downloads


@pytest.fixture
def device(tmp_path, monkeypatch):
  monkeypatch.setenv('CARROT_BIG_MODEL_DIR', str(tmp_path))
  monkeypatch.setattr(install, 'ROOT', tmp_path / 'lat2v')
  monkeypatch.setattr(install, 'ready', lambda: True)
  monkeypatch.setattr(sunny, 'lat2v_supported', lambda: True)
  monkeypatch.setattr(install, 'replay_passed', lambda: False)
  monkeypatch.setattr(lat2v_installer.carrot, 'parking_mode', lambda p: 'offroad')
  monkeypatch.setattr(lat2v_installer.carrot, 'strictly_parked', lambda p, mode=None, **kw: p.get_bool('IsOffroad'))
  return SimpleNamespace(get_bool={'IsOffroad'}.__contains__)


def package(monkeypatch):
  data = BytesIO()
  with zipfile.ZipFile(data, 'w') as z:
    z.writestr('accel.bf16', bytes(1024))
  raw = data.getvalue()
  monkeypatch.setattr(edge, 'SHA256', hashlib.sha256(raw).hexdigest())
  monkeypatch.setattr(edge, 'SIZE', len(raw))
  monkeypatch.setattr(sunny.urllib.request, 'urlopen', lambda url, timeout: BytesIO(raw))
  return raw


def test_independent_install_and_boot(device, monkeypatch):
  models = {key for big, key, _ in sunny.model_items() if big}
  assert {sunny.LAT2V, sunny.LAT2V_3, sunny.EDGE_C4} <= models
  assert sunny.requires_camera_pair(sunny.EDGE_C4) and not sunny.is_etcw(sunny.EDGE_C4)
  sunny.queue_lat2v()
  sunny.freeze_boot()
  request = sunny.choose_model(True, sunny.EDGE_C4, lambda: True, params=device)
  assert sunny.key_for(True) == sunny.EDGE_C4 and sunny.key_for(True, True) == sunny.LAT2V
  assert sunny.lat2v_install_status(None)['model'] == sunny.EDGE_C4
  assert {sunny.EDGE_C4, sunny.LAT2V, sunny.ETCW} <= model_downloads._protected()
  raw = package(monkeypatch)
  assert lat2v_installer.prepare_once(device, request) is None
  assert edge.path().read_bytes() == raw and edge.ready() and not sunny.lat2v_request()
  assert sunny.key_for(True) == sunny.EDGE_C4 and sunny.key_for(True, True) == sunny.LAT2V
  monkeypatch.setattr(sunny.library, 'boot_id', lambda: 'next')
  sunny.freeze_boot()
  assert sunny.key_for(True, True) == sunny.EDGE_C4 and sunny.edge_shadow_only(sunny.EDGE_C4)
  assert not sunny.edge_shadow_only(sunny.LAT2V)
  monkeypatch.setattr(install, 'replay_passed', lambda: True)
  assert not sunny.edge_shadow_only(sunny.EDGE_C4)
  edge.path().write_bytes(raw[:-1] + b'x')
  assert not edge.ready() and sunny.edge_shadow_only(sunny.EDGE_C4)
  assert sunny.lat2v_ready(sunny.LAT2V)
  sunny.queue_lat2v()
  assert sunny.key_for(True) == sunny.LAT2V and sunny.key_for(True, True) == sunny.EDGE_C4


def test_retry_and_cancel(device, monkeypatch):
  package(monkeypatch)
  monkeypatch.setattr(sunny.urllib.request, 'urlopen', lambda url, timeout: BytesIO(b'damaged'))
  request = sunny.queue_lat2v(sunny.EDGE_C4)
  assert lat2v_installer.prepare_once(device, request) == 60
  assert not edge.path().exists() and sunny.lat2v_request()['model'] == sunny.EDGE_C4
  assert sunny.lat2v_request()['state'] == 'retry_download'
  sunny.freeze_boot()
  assert sunny.key_for(True, True) == sunny.EDGE_C4 and not sunny.lat2v_ready(sunny.EDGE_C4)
  monkeypatch.setattr(install, 'ready', lambda: False)
  replacement = sunny.queue_lat2v()
  assert replacement['id'] != request['id'] and 'model' not in replacement
  assert not sunny.update_lat2v_request(request['id'], 'saved', verified=lambda: True)
  assert sunny.key_for(True) == sunny.LAT2V and sunny.lat2v_request() == replacement


def test_c4_and_park_guards(device, monkeypatch):
  with pytest.raises(ValueError):
    sunny.choose_model(False, sunny.EDGE_C4, lambda: True, params=device)
  with pytest.raises(sunny.Lat2vParkedError):
    sunny.choose_model(True, sunny.EDGE_C4, lambda: False, params=device)
  monkeypatch.setattr(sunny, 'lat2v_supported', lambda: False)
  with pytest.raises(ValueError):
    sunny.choose_model(True, sunny.EDGE_C4, lambda: True, params=device)
  assert not sunny.lat2v_request()


def test_only_first_row_can_change(monkeypatch):
  before = b'A'*1024 + b'B'*1024
  after = b'C'*1024 + b'B'*1024
  monkeypatch.setattr(edge, 'ORIGINAL', hashlib.sha256(before).hexdigest())
  monkeypatch.setattr(edge, 'TUNED', hashlib.sha256(after).hexdigest())
  assert edge.projection(before, after[:1024]) == after
  with pytest.raises(ValueError):
    edge.projection(before[::-1], after[:1024])
  with pytest.raises(ValueError):
    edge.projection(before, bytes(1024))
