import json
import sys
import time
from types import SimpleNamespace

import pytest

from formosalink.tests.test_platform import ORIGIN, client as client, pair
from openpilot.sunnypilot.formosalink.agent import background_scheduling
from openpilot.sunnypilot.formosalink.device_health import add_driving_status


def test_worker_summary_keeps_measurement_domain_and_privacy(tmp_path):
  path = tmp_path / 'sample'
  sample = {'at': 4., 'arch': 'gfx1200', 'pid': 314, 'model': 'not public', 'worker_busy': 54., 'total_bytes': 8 << 30, 'free_bytes': 1 << 30,
                'bridge_mv': 13200, 'bridge_w': 71.0, 'ppt_w': 90}
  path.write_text(json.dumps(sample))
  def capture(source, now=5., alive=True):
    health = {'health_valid': True}
    add_driving_status(health, source, now, path=path, alive=lambda pid: pid == 314 and alive)
    return health
  assert capture('usbGpu') == {'health_valid': True, 'driving_source': 'usbGpu', 'egpu_used_mib': 7168, 'egpu_worker_percent': 54.,
                                   'egpu_ppt_w': 90, 'egpu_bridge_w': 71., 'egpu_bridge_mv': 13200}
  empty = {'health_valid': True, 'driving_source': 'usbGpu'}
  assert capture('usbGpu', alive=False) == capture('usbGpu', 6.) == capture('usbGpu', 3.) == empty
  assert capture('internal') == {'health_valid': True, 'driving_source': 'internal'}
  assert capture('unknown') == {'health_valid': True}
  for bad in ({'bridge_mv': True}, {'ppt_w': 150}, {'worker_busy': float('nan')}, {'free_bytes': 10 << 30}):
    path.write_text(json.dumps(sample | bad))
    assert capture('usbGpu') == empty


@pytest.mark.parametrize('allowed,nice,expected', [({0, 3, 5}, 0, [{0, 3}, 15]), ({6}, 19, []), ({0, 1}, 11, [15])])
def test_background_stays_within_allowed_set(allowed, nice, expected):
  calls = []
  api = SimpleNamespace(sched_getaffinity=lambda _: allowed, sched_setaffinity=lambda _, cores: calls.append(cores),
                        PRIO_PROCESS=0, getpriority=lambda *_: nice, setpriority=lambda *args: calls.append(args[-1]))
  background_scheduling(api)
  assert calls == expected


def test_outage_window_reconnect_identity_isolation_and_expiry(tmp_path):
  from openpilot.sunnypilot.formosalink.power_history import PowerHistory
  identity = {'origin': 'https://example.net', 'device_id': 'one'}
  history = PowerHistory(tmp_path, identity)

  def capture(cache, now, active=True):
    info = {'health_valid': True, 'driving_source': 'usbGpu', 'egpu_bridge_w': 73, 'egpu_bridge_mv': 12400} if active else {}
    cache.append({'info': info, 'sampled_at': now})
    return info

  assert capture(history, 1, False) == {} and not history.path.exists()
  for n in range(40):
    capture(history, n * 5)
  cached = capture(PowerHistory(tmp_path, identity), 200, False)
  assert cached['bridge_history_at'] == list(range(40, 200, 5))
  assert 'egpu_bridge_w' not in cached
  assert capture(PowerHistory(tmp_path, dict(identity, device_id='two')), 205, False) == {}
  capture(history, 210)
  assert capture(history, 209, False) == {}
  capture(history, 400)
  assert capture(history, 701, False) == {}
  history.path.write_bytes(b'corrupt')
  assert 'bridge_history_at' not in capture(history, 702)


def test_signed_offline_window_through_carrot_provider_and_owner_api(tmp_path, client, monkeypatch):
  from openpilot.common import driving_source
  from openpilot.sunnypilot.formosalink.management import ManagementClient
  from openpilot.sunnypilot.formosalink.profile import CarrotStatusProvider
  device, private, _ = pair(client)
  identity = {'origin': ORIGIN, 'device_id': device}

  class State(dict):
    def update(self, timeout):
      self.logMonoTime = dict.fromkeys(self, time.monotonic_ns())

  sm = State(deviceState=SimpleNamespace(started=True, deviceType='mici'), modelV2=SimpleNamespace(actionModelSource='usbGpu'))
  sm.seen = sm.valid = dict.fromkeys(sm, True)
  provider = CarrotStatusProvider.__new__(CarrotStatusProvider)
  provider.params = SimpleNamespace(get_bool=lambda key: False)
  provider.sm, provider.session = sm, '00000000-0000-4000-8000-000000000000'
  monkeypatch.setitem(sys.modules, 'openpilot.system.hardware.usbgpu', SimpleNamespace(get_usbgpu_device=lambda: SimpleNamespace(speed_mbps=5000)))
  monkeypatch.setattr(driving_source, 'worker_metrics', lambda now, **kw: (
    now, {'egpu_bridge_w': 78, 'egpu_bridge_mv': 12480, 'egpu_smu_w': 64, 'socket_input_w': 92}))

  def disconnected(*args, **kwargs):
    raise ConnectionError('offline')

  def reconnect(url, *, json, timeout, stream):
    assert url == ORIGIN + '/api/v1/agent/sync' and stream
    assert json['payload']['remote_enabled'] is False
    response = client.post('/api/v1/agent/sync', json=json)
    return SimpleNamespace(raise_for_status=response.raise_for_status, iter_content=response.iter_bytes, close=response.close)

  offline = ManagementClient(identity, private, provider, tmp_path)
  previous = provider.capture()
  for index in range(1, 32):
    offline.power_history.append(dict(previous, info=previous['info'] | {'egpu_bridge_w': 65}, sampled_at=previous['sampled_at'] + 5 * (index - 32)))
  with pytest.raises(ConnectionError):
    offline.once(SimpleNamespace(post=disconnected))
  assert client.get('/api/v1/devices').json()['devices'][0]['health'] is None
  sm['modelV2'].actionModelSource = 'internal'
  ManagementClient(identity, private, provider, tmp_path).once(SimpleNamespace(post=reconnect))
  row = client.get('/api/v1/devices').json()['devices'][0]
  assert row['health_fresh'] and row['health']['driving_source'] == 'internal'
  assert row['health']['bridge_history_w'] == [65] * 31 + [78]
  assert row['health']['smu_history_w'] == [64] * 32
  assert row['health']['socket_history_w'] == [92] * 32
  assert not set(row['health']).intersection({'egpu_bridge_w', 'egpu_smu_w', 'socket_input_w'})
  store = client.app.state.store
  other = store.github_user('98235', 'history-other')
  client.cookies.set('formosalink_session', store.session(other), domain='formosapilot.dinglu-t.com', path='/api')
  assert client.get('/api/v1/devices').json()['devices'] == []


def test_legacy_power_window_missing_measurements_and_eviction(tmp_path):
  from contextlib import closing
  import sqlite3
  from openpilot.sunnypilot.formosalink.power_history import PowerHistory
  identity = {'origin': ORIGIN, 'device_id': 'test'}
  history = PowerHistory(tmp_path, identity)
  with closing(sqlite3.connect(history.path)) as db, db:
    db.execute('CREATE TABLE bridge (scope TEXT, stamp REAL PRIMARY KEY, watts REAL, mv INTEGER)')
    db.execute('INSERT INTO bridge VALUES(?,1,63,12345)', (history.scope,))
  for stamp in range(2, 41):
    info = {'health_valid': True, 'driving_source': 'usbGpu', 'egpu_bridge_w': 73, 'egpu_bridge_mv': 12400,
            'egpu_smu_w': 59, 'socket_input_w': True if stamp == 3 else 98}
    history.append({'info': info, 'sampled_at': stamp})
    if stamp == 3:
      assert info['smu_history_w'] == [None, 59, 59]
      assert info['socket_history_w'] == [None, 98, None]
  with closing(sqlite3.connect(history.path)) as db:
    assert db.execute('SELECT COUNT(*) FROM readings').fetchone() == (32,)
  history.append({'info': {}, 'sampled_at': 341})
  with closing(sqlite3.connect(history.path)) as db:
    assert db.execute('SELECT COUNT(*) FROM readings').fetchone() == (0,)
