import json
import math
import os

import numpy as np
import pytest

from openpilot.selfdrive.navigation import road_signals as module
from openpilot.selfdrive.navigation.road_signals import ANY, KINDS, METRES, RoadSignals, SignalReader

LAT, LON = 25.04, 121.55
NORTH = np.array([(0., 0.), (400., 0.)])


def places(tmp_path, *rows):
  """rows: north and east of the car in metres, kinds of road, course of the traffic it stops."""
  rows = sorted((round((LAT + n / METRES) * 1e5), round((LON + e / METRES / math.cos(math.radians(LAT))) * 1e5),
                 sum(1 << KINDS.index(k) for k in kinds), ANY if course is None else course // 2) for n, e, kinds, course in rows)
  lat, lon, kinds, course = np.array(rows).T
  np.savez(tmp_path / 's.npz', lat=np.diff(lat, prepend=0), lon=lon, kinds=kinds.astype(np.uint8), course=course.astype(np.uint8))
  return RoadSignals(tmp_path / 's.npz')


def test_only_lights_on_our_road_count_once_for_a_crossing(tmp_path):
  signals = places(tmp_path, (120, 1, ('primary',), None), (140, 0, ('primary', 'tertiary'), None),  # one crossing
                   (150, 14, ('primary',), None),      # a parallel road
                   (90, 2, ('secondary',), None),      # below the elevated road
                   (60, 0, ('primary',), 180),         # for the traffic coming towards us
                   (250, 0, ('primary',), 10), (-20, 0, ('primary',), None), (380, 0, ('primary',), None))
  assert signals.ahead(LAT, LON, NORTH, ('primary',)) == pytest.approx([120, 250], abs=1.5)
  assert signals.ahead(LAT, LON, NORTH, ('motorway',)) == [] == signals.ahead(LAT, LON, None, ())
  assert len(signals.around(LAT, LON, 700)) == 5  # those around 60, 90 and 120 m belong to two crossings


def test_the_distance_follows_the_road_through_a_bend(tmp_path):
  signals = places(tmp_path, (100, 80, ('tertiary',), None))
  assert signals.ahead(LAT, LON, np.array([(0., 0.), (100., 0.), (100., 200.)]), ('tertiary',)) == pytest.approx([180], abs=1.5)


def test_the_file_of_taiwan():
  signals = RoadSignals()
  assert 60_000 < len(signals.lat) == len(signals.lon) == len(signals.kinds) == len(signals.course)
  assert (np.diff(signals.lat) >= 0).all() and 20.5 < signals.lat.min() and signals.lat.max() < 26.6 and 117.5 < signals.lon.min() and signals.lon.max() < 122.5
  assert signals.kinds.min() > 0 and module.DATA.stat().st_size < 400_000
  assert not len(RoadSignals(module.DATA.with_name('none.npz')).lat)


def test_reader_drives_on_and_forgets(tmp_path):
  path = tmp_path / 'a.json'
  reader = SignalReader(path)
  assert reader.read(1., 10.) == (None, False)
  path.write_text(json.dumps({'time': 10., 'highway': False, 'signals': [15., 80.]}))
  assert reader.read(10.5, 10.) == (10., False)
  assert reader.read(12., 10.) == (60., False)      # the first one is passed
  assert reader.read(13.5, 10.) == (None, False)    # old
  path.write_text(json.dumps({'time': 20., 'highway': True, 'signals': []}))
  os.utime(path, ns=(1, 1))
  assert reader.read(20.1, 25.) == (None, True)
  path.write_text('[]')
  assert SignalReader(path).read(20.2, 25.) == (None, False)


def test_switch(tmp_path):
  path = tmp_path / 'web.json'
  assert module.wants_signals(path)
  path.write_text('{"vision_map_signals": false}')
  assert not module.wants_signals(path)
