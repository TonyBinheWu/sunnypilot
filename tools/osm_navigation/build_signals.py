#!/usr/bin/env python3
"""Packs the places of the traffic lights of a country from OpenStreetMap. Display only, OSM does not know their color.

Usage: python tools/osm_navigation/build_signals.py taiwan-latest.osm.pbf openpilot/selfdrive/assets/navigation/taiwan_signals.npz
Rows are sorted by latitude: lat and lon in 1e-5 degrees, the kinds of road the node lies on as bits, and the direction whose traffic it
stops in steps of two degrees, 255 for every direction. Data (c) OpenStreetMap contributors, ODbL.
"""
import math
from pathlib import Path
import sys

import numpy as np
import osmium

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from openpilot.selfdrive.navigation.road_signals import ANY, KINDS  # noqa: E402


def signal(tags):
  return tags.get('highway') == 'traffic_signals' or tags.get('highway') == 'crossing' and (
    tags.get('crossing') == 'traffic_signals' or tags.get('crossing:signals') == 'yes')


def main(source, target):
  nodes, kinds, ways = {}, {}, []
  for item in osmium.FileProcessor(source).with_locations().with_filter(osmium.filter.KeyFilter('highway')):
    if item.is_node():
      if signal(item.tags):
        nodes[item.id] = item.location.lat, item.location.lon, item.tags.get('traffic_signals:direction')
    elif item.is_way() and (kind := item.tags.get('highway', '').removesuffix('_link')) in KINDS:
      points = [(n.ref, n.lat, n.lon) for n in item.nodes if n.location.valid()]
      for i, (ref, lat, lon) in enumerate(points):
        if ref in nodes:
          near = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
          ways.append((ref, KINDS.index(kind), math.degrees(math.atan2((near[1][2] - near[0][2]) * math.cos(math.radians(lat)), near[1][1] - near[0][1])) % 360))
  directions = {}
  for ref, kind, course in ways:
    kinds[ref] = kinds.get(ref, 0) | 1 << kind
    side = nodes[ref][2]
    # Only where one way tells the direction, a crossing of two roads has none
    directions[ref] = None if ref in directions or side not in ('forward', 'backward') else (course + 180 * (side == 'backward')) % 360
  rows = sorted((round(nodes[ref][0] * 1e5), round(nodes[ref][1] * 1e5), bits, ANY if directions[ref] is None else round(directions[ref] / 2) % 180)
                for ref, bits in kinds.items())
  lat, lon, bits, course = np.array(rows).T
  Path(target).parent.mkdir(parents=True, exist_ok=True)
  np.savez_compressed(target, lat=np.diff(lat, prepend=0).astype(np.int32), lon=lon.astype(np.int32), kinds=bits.astype(np.uint8), course=course.astype(np.uint8))
  print(len(rows), 'signals', Path(target).stat().st_size // 1024, 'KiB')


if __name__ == '__main__':
  main(*sys.argv[1:3])
