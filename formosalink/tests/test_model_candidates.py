import json

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from formosalink.tests.test_platform import ORIGIN, client as client, pair
from openpilot.sunnypilot.formosalink.model_stage import stage
from openpilot.sunnypilot.formosalink.protocol import sign
from tools.dual_track.release import prepare, verify_pair  # noqa: TID251 - repository-root release tooling

URL = '/api/v1/agent/model-candidate'


class Loopback:
  def __init__(self, client):
    self.client = client

  def post(self, url, *, json, timeout, stream, allow_redirects):
    assert url == ORIGIN + URL and stream and not allow_redirects
    response = self.client.post(URL, json=json)
    response.iter_content = response.iter_bytes
    return Proxy(response)


class Proxy:
  def __init__(self, response):
    self.response = response

  def __enter__(self):
    return self.response

  def __exit__(self, *_):
    self.response.close()


@pytest.fixture
def release(tmp_path, client):
  device, key, _ = pair(client)
  root = tmp_path / 'model-releases'
  samples = [{'sample': f'{i:064x}', 'route': f'{i:064x}', 'owner_opt_in': True, 'device_opt_in': True,
              'training_rights': True, 'verified_labels': True, 'domain': 'tw' if i < 7 else 'highway'} for i in range(10)]
  inventory = {'samples': samples, 'held_out': ['f'*64]}
  lite, full = tmp_path/'lite.tinygrad', tmp_path/'full.int8.onnx'
  lite.write_bytes(b'lite-test')
  full.write_bytes(b'full-test' * 65536)
  folder = prepare(root, 5, inventory, lite, full)
  with pytest.raises(FileExistsError):
    prepare(root, 5, inventory, lite, full)
  signer = Ed25519PrivateKey.generate()
  public = signer.public_key().public_bytes_raw()
  (root / 'trusted.pub').write_bytes(public)
  (folder / 'pair.sig').write_bytes(signer.sign((folder / 'pair.json').read_bytes()))
  assert verify_pair(folder, public, 4) == 5
  return root, {'origin': ORIGIN, 'device_id': device}, key, public


@pytest.mark.parametrize('role,filename', [('lite', 'lite.tinygrad'), ('full', 'full.int8.onnx')])
def test_verified_staging_role_isolation_and_rollback(client, release, role, filename):
  root, identity, key, public = release
  cache = root.parent / 'staged'
  device = identity['device_id']
  session = Loopback(client)
  def download(installed=4):
    return stage(session, identity, key, cache, public, installed, role)
  with pytest.raises(ValueError, match='unavailable'):
    download()
  (root/'approved.json').write_text(json.dumps({'generation': 5, 'devices': {device: role}}))
  with pytest.raises(ValueError, match='wrong role'):
    stage(session, identity, key, cache, public, 0, 'full' if role == 'lite' else 'lite')
  assert download() == {'generation': 5, 'role': role, 'installed': False}
  assert sorted(p.name for p in (cache/'5').iterdir()) == sorted([filename, 'pair.json', 'pair.sig'])
  assert (cache/'5'/filename).read_bytes() == (root/'5'/filename).read_bytes()
  with pytest.raises(ValueError, match='obsolete'):
    download(0)


def test_staging_damage_never_exposes_partial_model(client, release):
  root, identity, key, public = release
  cache = root.parent / 'staged'
  (root/'approved.json').write_text(json.dumps({'generation': 5, 'devices': {identity['device_id']: 'lite'}}))
  (root/'5'/'lite.tinygrad').write_bytes(b'fake-test')
  with pytest.raises(ValueError, match='mismatch'):
    stage(Loopback(client), identity, key, cache, public, 4, 'lite')
  assert not list(cache.iterdir())
  (root/'5'/'pair.sig').write_bytes(bytes(64))
  with pytest.raises(ValueError, match='unavailable'):
    stage(Loopback(client), identity, key, cache, public, 4, 'lite')


def test_signed_nonce_role_and_revocation(client, release):
  root, identity, key, _ = release
  device = identity['device_id']
  (root/'approved.json').write_text(json.dumps({'generation': 5, 'devices': {device: 'lite'}}))
  def envelope():
    return sign(key, device, 'model-candidate', {'request': 'manifest'})
  body = envelope()
  reply = client.post(URL, json=body)
  assert reply.status_code == 200 and client.post(URL, json=body).status_code == 403
  full = reply.json()['pair']['full']
  body = sign(key, device, 'model-candidate', {'request': 'full', 'generation': 5, 'sha256': full['sha256']})
  assert client.post(URL, json=body).status_code == 403
  assert client.post(f'/api/v1/devices/{device}/revoke', json={}, headers={'Origin': ORIGIN}).status_code == 200
  assert client.post(URL, json=envelope()).status_code == 403
