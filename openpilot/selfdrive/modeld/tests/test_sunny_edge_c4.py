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


def test_r2_is_separate_from_r1(device, monkeypatch):
  r1 = package(monkeypatch)
  edge.install_head(lambda: True)
  assert edge.path().read_bytes() == r1 and not edge.ready(sunny.EDGE_R2)
  request = sunny.queue_lat2v(sunny.EDGE_R2)
  assert sunny.lat2v_request()['model'] == sunny.EDGE_R2
  assert {sunny.EDGE_R2, sunny.LAT2V, sunny.ETCW} <= model_downloads._protected()
  stream = BytesIO()
  binary = b'\x7fELFtest'
  with zipfile.ZipFile(stream, 'w') as z:
    z.writestr('accel.bf16', bytes(1024))
    z.writestr('refine.f32', bytes(12))
    z.writestr('longitudinal.elf', binary)
  raw = stream.getvalue()
  monkeypatch.setattr(edge, 'R2_SIZE', len(raw))
  monkeypatch.setattr(edge, 'R2_SHA256', hashlib.sha256(raw).hexdigest())
  monkeypatch.setattr(sunny.urllib.request, 'urlopen', lambda url, timeout: BytesIO(raw))
  assert lat2v_installer.prepare_once(device, request) == 60  # Kernel pin must match too.
  assert not edge.ready(sunny.EDGE_R2) and edge.ready()
  monkeypatch.setattr(edge, 'R2_KERNEL', hashlib.sha256(binary).hexdigest())
  assert lat2v_installer.prepare_once(device, request) is None
  sunny.freeze_boot()
  assert sunny.key_for(True, True) == sunny.EDGE_R2 and sunny.edge_shadow_only(sunny.EDGE_R2)
  assert edge.path().read_bytes() == r1 and edge.path(sunny.EDGE_R2).read_bytes() == raw
  assert sunny.queue_lat2v(sunny.EDGE_C4) == {}
  assert sunny.key_for(True) == sunny.EDGE_C4 and sunny.key_for(True, True) == sunny.EDGE_R2
  assert set(sunny.EDGE_MODELS) <= model_downloads._protected()


def test_edge_r2_inputs_and_output_limits():
  import numpy as np
  from openpilot.selfdrive.alpamayo.edge_longitudinal import MEAN, STD, check_output, longitudinal, model_input
  params = np.array([0.4, 0.2, 0.1], dtype=np.float32)
  def run(speed, accel, last=0.):
    xyz = np.zeros((20, 3), np.float32)
    xyz[1:, 0] = np.cumsum(np.linspace(speed - last, speed, 19) * .1)
    plan = np.zeros((64, 2), np.float32)
    plan[:, 0] = (accel - MEAN) / STD
    x = model_input(plan, xyz, speed)
    refined = longitudinal(x, params)
    check_output(x, refined)
    assert np.array_equal(refined[20:], plan[20:, 0])
    return x, (refined - plan[:, 0]) * STD
  held, delta = run(0., .12)
  assert -.1 <= delta[8] < 0
  for speed, accel in ((0., .5), (1., .2), (18., .25), (26., -.05), (30., -1.5)):
    assert not run(speed, accel)[1].any()
  highway, _ = run(26., .3)
  highway[130:133] = [.2, .4, .2]
  assert 0 < (longitudinal(highway, params)[8] - highway[8]) * STD <= .080001
  highway[132] = -.1
  assert np.array_equal(longitudinal(highway, params), highway[:64])
  for bad in (np.full(64, np.nan), held[:64] + .3, held[:64] + .001):
    with pytest.raises(ValueError):
      check_output(held, bad)
  with pytest.raises(ValueError):
    run(0., np.nan)
