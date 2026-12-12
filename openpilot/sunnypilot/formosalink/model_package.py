"""Small signed manifests shared by the publisher, QA service and staging client."""
import json
import re

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

NAMES = {'lite': ('lite.dlc', 'lite.tinygrad'), 'full': ('full.fp16.onnx', 'full.int8.onnx')}
MAX_MODEL = 16 * 2**30


def digest(value):
  return type(value) is str and re.fullmatch('[0-9a-f]{64}', value) is not None


def canonical_pair(value):
  return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def signed_pair(raw, signature, key, installed):
  if type(installed) is not int or installed < 0 or len(raw) > 8192 or len(signature) != 64:
    raise ValueError('invalid release metadata')
  Ed25519PublicKey.from_public_bytes(key).verify(signature, raw)
  pair = json.loads(raw)
  if not isinstance(pair, dict) or canonical_pair(pair) != raw:
    raise ValueError('noncanonical manifest')
  if (set(pair) != {'generation', 'dataset_sha256', 'lite', 'full'} or not digest(pair['dataset_sha256'])
      or type(pair['generation']) is not int or not installed < pair['generation'] < 2**63):
    raise ValueError('bad or obsolete manifest')
  for role, choices in NAMES.items():
    item = pair[role]
    if (not isinstance(item, dict) or set(item) != {'file', 'bytes', 'sha256'} or item['file'] not in choices
        or not digest(item['sha256']) or type(item['bytes']) is not int or not 0 < item['bytes'] <= MAX_MODEL):
      raise ValueError('invalid artifact metadata')
  if pair['lite']['sha256'] == pair['full']['sha256']:
    raise ValueError('expected distinct builds')
  return pair


def member(root, name):
  path = root / name
  if path.is_symlink() or path.resolve(strict=True).parent != root or not path.is_file():
    raise ValueError('invalid package member')
  return path


def small(root, name, limit):
  with member(root, name).open('rb') as handle:
    data = handle.read(limit + 1)
  if len(data) > limit:
    raise ValueError('oversized metadata')
  return data
