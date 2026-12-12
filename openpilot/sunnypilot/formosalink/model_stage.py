"""One-shot QA download. Never runs in agent.main or deserializes, loads or enables a model."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time

from openpilot.sunnypilot.formosalink.identity import read
from openpilot.sunnypilot.formosalink.model_package import NAMES, canonical_pair, signed_pair
from openpilot.sunnypilot.formosalink.protocol import sign
from openpilot.sunnypilot.formosalink.service_policy import self_hosted_origin


def stage(session, identity, private, root, public_key, installed, role):
  origin = self_hosted_origin(identity['origin'])
  if role not in NAMES or not origin.startswith('https://') or type(installed) is not int or installed < 0:
    raise ValueError('invalid staging configuration')
  root = Path(root)
  root.mkdir(mode=0o700, parents=True, exist_ok=True)
  # Keep every generation immutable. A downgrade of the server pointer must
  # not silently replace a newer, already verified local candidate.
  highest = max((int(p.name) for p in root.iterdir() if p.is_dir() and p.name.isascii() and p.name.isdecimal()), default=0)
  expires = time.monotonic() + 1800

  def chunks(payload, limit):
    body = sign(private, identity['device_id'], 'model-candidate', payload)
    with session.post(origin+'/api/v1/agent/model-candidate', json=body, timeout=(5, 30), stream=True,
                      allow_redirects=False) as response:
      if response.status_code != 200:
        raise ValueError('candidate unavailable')
      received = 0
      for chunk in response.iter_content(256 * 1024):
        received += len(chunk)
        if received > limit or time.monotonic() > expires:
          raise ValueError('download limit exceeded')
        yield chunk

  result = json.loads(b''.join(chunks({'request': 'manifest'}, 16384)))
  if set(result) != {'role', 'pair', 'signature'} or result['role'] != role:
    raise ValueError('wrong role')
  raw = canonical_pair(result['pair'])
  signature = base64.b64decode(result['signature'], validate=True)
  pair = signed_pair(raw, signature, public_key, max(highest, installed))
  item = pair[role]
  final = root / str(pair['generation'])
  if shutil.disk_usage(root).free < item['bytes'] + 512 * 2**20:
    raise ValueError('insufficient staging space')
  with tempfile.TemporaryDirectory(dir=root) as scratch:
    directory = Path(scratch)
    payload = {'request': role, 'generation': pair['generation'], 'sha256': item['sha256']}
    checksum = hashlib.sha256()
    with (directory / item['file']).open('xb') as f:
      for data in chunks(payload, item['bytes']):
        f.write(data)
        checksum.update(data)
      if f.tell() != item['bytes'] or checksum.hexdigest() != item['sha256']:
        raise ValueError('artifact mismatch')
      f.flush()
      os.fsync(f.fileno())
    (directory / 'pair.json').write_bytes(raw)
    (directory / 'pair.sig').write_bytes(signature)
    if final.exists():
      raise FileExistsError('already staged')
    directory.rename(final)
  return {'generation': pair['generation'], 'role': role, 'installed': False}


if __name__ == '__main__':
  import requests
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument('--identity-dir', type=Path, required=True)
  parser.add_argument('--cache', type=Path, required=True)
  parser.add_argument('--trusted-key', type=Path, required=True)
  parser.add_argument('--installed-generation', type=int, required=True)
  parser.add_argument('--role', choices=tuple(NAMES), required=True)
  args = parser.parse_args()
  credentials, key, _ = read(args.identity_dir)
  with requests.Session() as session:
    print(json.dumps(stage(session, credentials, key, args.cache, args.trusted_key.read_bytes(), args.installed_generation, args.role)))
