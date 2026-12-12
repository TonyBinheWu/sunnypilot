import hashlib
import json

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from .release import training_mix, verify_pair


def test_consent_split_reproducible_and_heldout_excluded():
  data = [{'sample': f'{i:064x}', 'route': f'{i:064x}', 'owner_opt_in': True, 'device_opt_in': True, 'training_rights': True,
           'verified_labels': True, 'domain': 'tw' if i < 12 else 'highway'} for i in range(15)]
  held = {data[0]['route']}
  for i, key in enumerate(['owner_opt_in', 'device_opt_in', 'training_rights', 'verified_labels'], 1):
    data[i][key] = False
  result = training_mix(data, held)
  assert result == training_mix(reversed(data), held)
  assert result['tw'] == [item['sample'] for item in data[5:12]]
  assert len(result['highway']) == 3
  with pytest.raises(ValueError):
    training_mix(data[:-1], held)
  with pytest.raises(ValueError):
    training_mix(data + [data[-1]], held)


def test_verify_both_models_before_accepting_generation(tmp_path):
  private = Ed25519PrivateKey.generate()
  public = private.public_key().public_bytes_raw()
  manifest = {'generation': 8, 'dataset_sha256': 'a'*64}
  for role, name in [('lite', 'lite.dlc'), ('full', 'full.fp16.onnx')]:
    data = role.encode()
    (tmp_path / name).write_bytes(data)
    manifest[role] = {'file': name, 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
  raw = json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()
  (tmp_path / 'pair.json').write_bytes(raw)
  (tmp_path / 'pair.sig').write_bytes(private.sign(raw))
  assert verify_pair(tmp_path, public, 7) == 8
  with pytest.raises(ValueError, match='obsolete'):
    verify_pair(tmp_path, public, 8)
  with pytest.raises(InvalidSignature):
    verify_pair(tmp_path, Ed25519PrivateKey.generate().public_key().public_bytes_raw(), 7)
  (tmp_path / 'full.fp16.onnx').write_bytes(b'bad!')
  with pytest.raises(ValueError, match='mismatch'):
    verify_pair(tmp_path, public, 7)
