"""Builds the navigation data of one country from OpenStreetMap: the road network for Valhalla and the search file.

  pip install pyvalhalla==3.9.3 osmium zstandard
  python -m tools.osm_navigation.build_package taiwan-latest.osm.pbf out --built 2026-12-27

Leaves navigation-taiwan.json, taiwan-roads.tar.zst and taiwan-places.zst in out. The device downloads them, see
openpilot/selfdrive/carrot/server/features/navigation_data.py. Data (c) OpenStreetMap contributors, ODbL.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

COUNTRY = 'taiwan'


def run(*command, **options):
  print('+', *command[:4], flush=True)
  return subprocess.run([str(c) for c in command], check=True, **options)


def roads(source, work, target):
  tiles, admins, config = work / 'tiles', work / 'admins.sqlite', work / 'valhalla.json'
  tiles.mkdir(parents=True, exist_ok=True)
  # The configuration is only used here. The device has its own.
  options = ('--mjolnir-tile-dir', tiles, '--mjolnir-tile-extract', target, '--mjolnir-admin', admins, '--mjolnir-concurrency', os.cpu_count() or 2)
  config.write_bytes(run(sys.executable, '-m', 'valhalla.valhalla_build_config', *options, stdout=subprocess.PIPE).stdout)
  import valhalla
  programs = Path(valhalla.__file__).parent / 'bin'
  run(programs / 'valhalla_build_admins', '-c', config, source)
  run(programs / 'valhalla_build_tiles', '-c', config, source)
  run(sys.executable, '-m', 'valhalla.valhalla_build_extract', '-c', config, '--overwrite')


def compress(source, target):
  import zstandard
  digest = hashlib.sha256()
  with source.open('rb') as f:
    while chunk := f.read(1 << 20):
      digest.update(chunk)
  size = source.stat().st_size
  with source.open('rb') as f, target.open('wb') as out:
    zstandard.ZstdCompressor(level=15, threads=-1).copy_stream(f, out, size=size)
  return {'name': target.name, 'bytes': target.stat().st_size, 'size': size, 'sha256': digest.hexdigest()}


def check(tar, places):
  """A route and an address everybody knows, so that no broken data is published."""
  from openpilot.selfdrive.navigation.places import Places
  from valhalla import Actor, get_config
  found = Places(places).search('台北市信義區信義路五段7號')
  if not found or abs(found[0]['latitude'] - 25.0337) > .01:
    raise SystemExit('the search file does not know Taipei 101')
  actor = Actor(get_config(tile_extract=str(tar), tile_dir='', verbose=False))
  for a, b, least, most in (((25.0478, 121.5170), (25.0337, 121.5645), 4, 12), ((25.0478, 121.5170), (22.6394, 120.3025), 330, 400)):
    answer = json.loads(actor.route(json.dumps({'locations': [{'lat': a[0], 'lon': a[1]}, {'lat': b[0], 'lon': b[1]}], 'costing': 'auto'})))
    length = answer['trip']['summary']['length']
    if not least < length < most:
      raise SystemExit(f'a route has {length} km')


def main():
  cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  cli.add_argument('source', type=Path)
  cli.add_argument('target', type=Path)
  cli.add_argument('--built', required=True, help='date of the OpenStreetMap data, YYYY-MM-DD')
  args = cli.parse_args()
  work = args.target / 'work'
  work.mkdir(parents=True, exist_ok=True)
  tar, places = work / f'{COUNTRY}.tar', work / f'{COUNTRY}.places'
  roads(args.source.resolve(), work.resolve(), tar.resolve())
  run(sys.executable, '-m', 'tools.osm_navigation.build_places', args.source, places)
  check(tar, places)
  files = {'roads': compress(tar, args.target / f'{COUNTRY}-roads.tar.zst'), 'places': compress(places, args.target / f'{COUNTRY}-places.zst')}
  manifest = {'version': 1, 'country': COUNTRY, 'built': args.built, 'attribution': '© OpenStreetMap contributors, ODbL', 'files': files}
  (args.target / f'navigation-{COUNTRY}.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding='utf-8')
  print(json.dumps(manifest, ensure_ascii=False, indent=1))


if __name__ == '__main__':
  main()
