#!/usr/bin/env python3
"""Packs how many lanes the roads of a country have in the direction of travel. Display only.

Usage: python tools/osm_navigation/build_lanes.py taiwan-latest.osm.pbf openpilot/selfdrive/assets/navigation/taiwan_lanes.npz
Only roads whose map entry says it. An odd number for both directions together is left out, nobody knows whose the odd one is.
Data (c) OpenStreetMap contributors, ODbL.
"""
import re
import sys
from pathlib import Path

import numpy as np
import osmium

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from openpilot.selfdrive.navigation.road_signals import KINDS  # noqa: E402
from tools.osm_navigation.build_facts import Way, chains, simple  # noqa: E402

MOST = 7


def number(text):
  return int(text) if re.fullmatch(r'\d', text or '') and 0 < int(text) <= MOST else 0


def lanes(tags, oneway, backwards):
  """Lanes in one direction of travel, 0 when the map does not tell."""
  if oneway:
    return number(tags.get('lanes'))
  own = number(tags.get('lanes:' + ('backward' if backwards else 'forward')))
  if own:
    return own
  total = re.fullmatch(r'\d{1,2}', tags.get('lanes') or '')
  total = int(total[0]) if total else 0
  other = number(tags.get('lanes:' + ('forward' if backwards else 'backward')))
  if other:
    return total - other if 0 < total - other <= MOST else 0
  return total // 2 if total and total % 2 == 0 and total // 2 <= MOST else 0


def main(source, target):
  ways = []
  for item in osmium.FileProcessor(source, osmium.osm.NODE | osmium.osm.WAY).with_locations():
    if not item.is_way():
      continue
    kind = item.tags.get('highway', '')
    base = kind.removesuffix('_link')
    if base not in KINDS or not item.tags.get('lanes') or sum(n.location.valid() for n in item.nodes) < 2:
      continue
    way, tags = Way(item, base, kind != base), {k: item.tags.get(k) for k in ('lanes', 'lanes:forward', 'lanes:backward')}
    for backwards, row in ((False, way),) if way.oneway else ((False, way), (True, way.reversed())):
      row.count = lanes(tags, way.oneway, backwards)
      if row.count > 1:  # a single lane needs no number
        ways.append(row)
  rows = [(row[0], simple(points)) for row, points in chains(ways, lambda a, b: (a.kind, a.link, a.count) == (b.kind, b.link, b.count))]
  flat = np.round(np.array([p for _, points in rows for p in points]) * 1e5).astype(np.int32)
  Path(target).parent.mkdir(parents=True, exist_ok=True)
  np.savez_compressed(
    target, line_lat=np.diff(flat[:, 0], prepend=0).astype(np.int32), line_lon=np.diff(flat[:, 1], prepend=0).astype(np.int32),
    line_size=np.array([len(p) for _, p in rows], np.uint16), line_road=np.array([KINDS.index(w.kind) * 2 + w.link for w, _ in rows], np.uint8),
    line_value=np.array([w.count for w, _ in rows], np.uint8))
  print(len(rows), 'lines', len(flat), 'points', Path(target).stat().st_size // 1024, 'KiB')
  print(dict(zip(*np.unique([w.count for w, _ in rows], return_counts=True), strict=True)))


if __name__ == '__main__':
  main(*sys.argv[1:3])
