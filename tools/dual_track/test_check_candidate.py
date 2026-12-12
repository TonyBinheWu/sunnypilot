import json

import pytest

from . import check_candidate as check


class Fixture:
  def __init__(self, installed=False):
    branch = check.CANDIDATE if installed else 'carrot-wip'
    self.params = dict.fromkeys(check.PARAMS.split(','), False)
    self.params.update(IsOffroad=True, GitCommit='a'*40, GitBranch=branch, DeviceType='mici')
    self.git = {'state': 'ok', 'available': True, 'checked_at': 1000, 'branch': branch, 'upstream': 'origin/' + branch,
                'head': 'a'*40, 'target_head': 'a'*40, 'ahead': 0, 'behind': 0}
    self.selector = {'offroad': True, 'internal_build_failed': False, 'failed': [], 'job': {}, 'runtime': None,
                     'boot': {'small': 'local', 'primary': 'internal' if installed else 'auto'}}
    if installed:
      self.selector['standard_only'] = True
    self.force = {'requested': False, 'active': False, 'pending': False}
    self.calls = []

  def get(self, ip, path):
    self.calls.append(path)
    assert ip == '192.168.2.20'
    return {'ok': True, **{
      'params_bulk?names=' + check.PARAMS: {'values': self.params},
      'device/forced_offroad': self.force,
      'tools/git_status': self.git,
      'egpu/model': {'engaged': False, 'active': False, 'library': {'selector': self.selector}},
    }[path]}


def verify(fixture, installed=False):
  return check.check('192.168.2.20', 'a'*40, installed=installed, fetch=fixture.get, clock=lambda: 1001)


@pytest.mark.parametrize('installed', [False, True])
def test_known_revision_checked_twice_without_control_requests(installed):
  device = Fixture(installed)
  result = verify(device, installed)
  assert result['snapshot_matches'] and result['writes'] == 0
  assert len(device.calls) == 6 and device.calls[:2] == device.calls[-2:]
  assert '192.168' not in json.dumps(result)


@pytest.mark.parametrize('name,key,value', [
  ('git', 'head', 'b'*40), ('git', 'target_head', 'b'*40), ('git', 'upstream', 'origin/other'),
  ('git', 'checked_at', 880), ('git', 'checked_at', 1007), ('git', 'available', False),
  ('git', 'behind', 1), ('git', 'ahead', False), ('git', 'auto_update', {'status': 'pulling'}),
  ('params', 'GitCommit', 'b'*40), ('params', 'GitBranch', 'other'), ('params', 'DeviceType', 'tizi'),
  ('params', 'IsOffroad', 1), ('params', 'IsOnroad', True), ('params', 'IsEngaged', True),
  ('params', 'ForceOffroadActive', True), ('params', 'UsbGpuLoading', True), ('params', 'UsbGpuActive', True),
  ('force', 'pending', True), ('force', 'active', True), ('force', 'requested', True),
  ('selector', 'internal_build_failed', True), ('selector', 'runtime', {'source': 'internal'}),
  ('selector', 'job', {'state': 'preparing'}), ('selector', 'standard_only', False),
  ('selector', 'boot', {'small': 'local', 'primary': 'auto'}), ('selector', 'failed', ['local']),
])
def test_fail_closed_on_stale_or_wrong_state(name, key, value):
  device = Fixture(True)
  getattr(device, name)[key] = value
  with pytest.raises(check.Blocked):
    verify(device, True)


def test_recheck_detects_ignition_change():
  device = Fixture()
  def changed(ip, path):
    if len(device.calls) == 4:
      device.params['IsOnroad'] = True
    return device.get(ip, path)
  with pytest.raises(check.Blocked, match='offroad'):
    check.check('192.168.2.20', 'a'*40, fetch=changed, clock=lambda: 1001)


@pytest.mark.parametrize('address', ['0.0.0.0', 'localhost', '192.168.1.1:8000', '8.8.8.8', '127.0.0.1'])
def test_reject_other_destinations_without_connecting(address):
  with pytest.raises(check.Blocked, match='private'):
    check.check(address, 'a'*40, fetch=pytest.fail)


def test_reject_duplicate_fields():
  with pytest.raises(check.Blocked):
    json.loads('{"active":true,"active":false}', object_pairs_hook=check.unique)


@pytest.mark.parametrize('status,encoding,length', [
  (200, 'identity', '2'), (302, 'identity', '2'), (200, 'gzip', '2'),
  (200, 'identity', '0'), (200, 'identity', '3'), (200, 'identity', str(check.LIMIT + 1)),
])
def test_direct_get_closes_on_short_oversized_or_redirected_response(monkeypatch, status, encoding, length):
  calls = []
  class Connection:
    def __init__(self, host, port, timeout):
      calls.append((host, port, timeout))
      self.status = status

    def request(self, method, path, *, headers):
      calls.append((method, path))
      assert headers['Accept-Encoding'] == 'identity'

    def getresponse(self):
      return self

    def getheader(self, key, default):
      return {'Content-Encoding': encoding, 'Content-Length': length}.get(key, default)

    def read(self, size):
      assert 0 < size <= check.LIMIT
      return b'{}'

    def close(self):
      calls.append('closed')

  monkeypatch.setattr(check.http.client, 'HTTPConnection', Connection)
  if (status, encoding, length) == (200, 'identity', '2'):
    assert check.read_json('192.168.2.20', 'tools/git_status') == {}
  else:
    with pytest.raises(check.Blocked):
      check.read_json('192.168.2.20', 'tools/git_status')
  assert calls == [('192.168.2.20', 7000, 4), ('GET', '/api/tools/git_status'), 'closed']
