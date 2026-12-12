"""Offline dataset selection and paired release verification. Never uploads, installs or unpickles models."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

from openpilot.sunnypilot.formosalink.model_package import NAMES, MAX_MODEL, canonical_pair, digest, member, signed_pair, small


def training_mix(samples, held_out):
  """Input IDs are hashes. Only use independently authorized, non-held-out training examples."""
  if not held_out or not all(digest(route) for route in held_out):
    raise ValueError('provide a held-out route list')
  groups = {'tw': [], 'highway': []}
  seen = set()
  for item in samples:
    if not digest(item['sample']) or not digest(item['route']) or item['sample'] in seen:
      raise ValueError('bad or repeated sample')
    seen.add(item['sample'])
    if (item['owner_opt_in'] is not True or item['device_opt_in'] is not True or item['route'] in held_out
        or item['training_rights'] is not True or item['verified_labels'] is not True):
      continue
    if item['domain'] not in groups:
      raise ValueError('unknown domain')
    groups[item['domain']].append(item['sample'])
  n = min(len(groups['tw']) // 7, len(groups['highway']) // 3)
  if not n:
    raise ValueError('insufficient eligible samples')
  return {key: sorted(groups[key])[:n * ratio] for key, ratio in [('tw', 7), ('highway', 3)]}


def verify_pair(directory, trusted_public_key, installed_generation):
  """Verify the exact signed bytes against an out-of-band key, then hash both payloads."""
  root = Path(directory).resolve(strict=True)
  pair = signed_pair(small(root, 'pair.json', 8192), small(root, 'pair.sig', 64), trusted_public_key, installed_generation)
  for role in NAMES:
    item = pair[role]
    path = member(root, item['file'])
    with path.open('rb') as handle:
      if path.stat().st_size != item['bytes'] or hashlib.file_digest(handle, 'sha256').hexdigest() != item['sha256']:
        raise ValueError('artifact mismatch')
  return pair['generation']


def prepare(root, generation, inventory, lite, full):
  """Build an unsigned candidate. The release key must never be on the training host."""
  if type(generation) is not int or not 0 < generation < 2**63:
    raise ValueError('invalid generation')
  selected = training_mix(inventory['samples'], set(inventory['held_out']))
  pair = {'generation': generation, 'dataset_sha256': hashlib.sha256(canonical_pair(selected)).hexdigest()}
  root = Path(root)
  root.mkdir(parents=True, exist_ok=True)
  destination = root / str(generation)
  with tempfile.TemporaryDirectory(dir=root) as scratch:
    directory = Path(scratch)
    for role, source in [('lite', Path(lite)), ('full', Path(full))]:
      if source.is_symlink() or source.name not in NAMES[role] or not source.is_file() or not 0 < source.stat().st_size <= MAX_MODEL:
        raise ValueError('invalid model file')
      path = directory / source.name
      shutil.copyfile(source, path)
      with path.open('rb') as f:
        pair[role] = {'file': path.name, 'bytes': path.stat().st_size, 'sha256': hashlib.file_digest(f, 'sha256').hexdigest()}
    if pair['lite']['sha256'] == pair['full']['sha256']:
      raise ValueError('expected distinct builds')
    (directory / 'pair.json').write_bytes(canonical_pair(pair))
    if destination.exists():
      raise FileExistsError('immutable generation already exists')
    directory.rename(destination)
  return destination


if __name__ == '__main__':
  parser = argparse.ArgumentParser(description=__doc__)
  subs = parser.add_subparsers(dest='operation', required=True)
  subs.add_parser('mix').add_argument('inventory', type=Path)
  build = subs.add_parser('prepare')
  for name in ('directory', 'inventory', 'lite', 'full'):
    build.add_argument(name, type=Path)
  build.add_argument('--generation', type=int, required=True)
  check = subs.add_parser('verify')
  check.add_argument('directory', type=Path)
  check.add_argument('--trusted-key', type=Path, required=True)
  check.add_argument('--installed-generation', type=int, required=True)
  args = parser.parse_args()
  if args.operation == 'mix':
    inventory = json.loads(args.inventory.read_bytes())
    print(json.dumps(training_mix(inventory['samples'], set(inventory['held_out']))))
  elif args.operation == 'prepare':
    print(prepare(args.directory, args.generation, json.loads(args.inventory.read_bytes()), args.lite, args.full))
  else:
    generation = verify_pair(args.directory, args.trusted_key.read_bytes(), args.installed_generation)
    print(json.dumps({'verified_generation': generation, 'installed': False}))
