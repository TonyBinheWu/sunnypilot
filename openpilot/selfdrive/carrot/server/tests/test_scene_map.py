import asyncio
import gzip
import math
import os
import time
from types import SimpleNamespace

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
import pytest

from openpilot.selfdrive.carrot.server.features import scene_map
from openpilot.selfdrive.carrot.server.features.scene_map import SceneTiles, near, snapshot
from openpilot.selfdrive.navigation import scene_pose
from openpilot.selfdrive.navigation.scene_pose import Heading

HOME = (25.0375, 121.5637)
TILE = (13724, 7014)


def test_heading_turns_with_the_car_between_fixes_and_follows_the_course():
  heading = Heading()
  assert heading.update(0., HOME, None, 0., 0., 1) is None  # parked since the start: unknown, not north
  assert heading.update(.1, HOME, 1., 10., 0., 2) == pytest.approx(1.)
  for i in range(10):
    value = heading.update(.2 + i * .1, HOME, 1., 10., .2, 2)  # the same fix is not counted again
  assert value == pytest.approx(1.2, abs=.02)
  assert 1.2 < heading.update(1.2, HOME, 1.4, 10., 0., 3) < 1.4


def test_heading_is_kept_at_a_red_light_but_not_after_moving_unseen():
  heading = Heading()
  heading.update(0., HOME, 2., 10., 0., 1)
  for i in range(1, 100):
    value = heading.update(i * .5, HOME, None, 0., 0., i)
  assert value == pytest.approx(2.)
  assert heading.update(50., (HOME[0] + .001, HOME[1]), None, 1., 0., 200) is None
  heading.update(50.1, HOME, 2., 10., 0., 201)
  assert heading.update(60., HOME, None, 0., 0., 202) is None  # a gap in the data


def pose(**changes):
  return {'lat': HOME[0], 'lon': HOME[1], 'heading': 1., 'speed': 10., 'yawRate': 0., 'fix': int(99.5e9), 'time': 100.} | changes


def test_only_a_recent_position_is_published():
  assert snapshot(pose(), 100.)['age'] == .5
  assert snapshot(None, 100.) is None
  assert snapshot(pose(), 103.) is None
  assert snapshot(pose(fix=int(101e9)), 100.) is None


def test_only_tiles_around_the_car_can_be_requested():
  assert near(pose(), *TILE) and near(pose(), TILE[0] + 1, TILE[1] - 1)
  assert not near(pose(), TILE[0] + 2, TILE[1]) and not near(None, *TILE)


class Reader:
  def __init__(self):
    self.pose = pose()

  def read(self):
    now = time.monotonic()
    return self.pose and self.pose | {'fix': int((now - .2) * 1e9), 'time': now}


def serve(tmp_path, upstream, run):
  async def main():
    calls = []

    async def source(request):
      calls.append((request.path, request.headers['User-Agent']))
      return upstream()

    osm = web.Application()
    osm.router.add_get('/{z}/{x}/{y}.mvt', source)
    async with TestServer(osm) as server, aiohttp.ClientSession() as session:
      app, reader = web.Application(), Reader()
      app['http'] = session
      original, scene_map.TILE_URL = scene_map.TILE_URL, ''
      try:
        store = SceneTiles.__init__.__defaults__
        SceneTiles.__init__.__defaults__ = (str(server.make_url('/{z}/{x}/{y}.mvt')).replace('%7B', '{').replace('%7D', '}'),)
        scene_map.register(app, tmp_path, reader)
      finally:
        SceneTiles.__init__.__defaults__, scene_map.TILE_URL = store, original
      async with TestClient(TestServer(app)) as client:
        await run(client, calls, reader)
  asyncio.run(main())


def test_tiles_are_kept_and_survive_a_lost_connection(tmp_path):
  answers = {'status': 200}

  def upstream():
    return web.Response(status=answers['status'], body=b'roads')

  async def run(client, calls, reader):
    path = f'/api/navigation/scene/tiles/{TILE[0]}/{TILE[1]}.pbf'
    for _ in range(3):
      response = await client.get(path)
      assert response.status == 200 and await response.read() == b'roads'
    assert len(calls) == 1 and 'CarrotPilot' in calls[0][1]
    kept = tmp_path / 'scene' / f'{TILE[0]}_{TILE[1]}.gz'
    assert gzip.decompress(kept.read_bytes()) == b'roads'
    os.utime(kept, (1, 1))
    answers['status'] = 503
    for _ in range(3):
      assert await (await client.get(path)).read() == b'roads'
    assert len(calls) == 2  # tried once, then left alone for a while
    assert (await client.get(f'/api/navigation/scene/tiles/{TILE[0] + 1}/{TILE[1]}.pbf')).status == 503
    assert (await client.get('/api/navigation/scene/tiles/1/1.pbf')).status == 404
    reader.pose = None
    assert (await (await client.get('/api/navigation/scene')).json()) == {'ok': True, 'pose': None}
    assert (await client.get(path)).status == 404
  serve(tmp_path, upstream, run)


def test_old_tiles_make_room(tmp_path, monkeypatch):
  monkeypatch.setattr(scene_map, 'CACHE_LIMIT', 25)
  monkeypatch.setattr(scene_map, 'RESERVE', 0)
  store = SceneTiles(tmp_path)
  for i in range(4):
    store.keep(i, 0, b'0123456789')
    os.utime(tmp_path / 'scene' / f'{i}_0.gz', (1000 + i, 1000 + i))
  store.keep(9, 0, b'0123456789')
  assert sorted(p.name for p in (tmp_path / 'scene').iterdir()) == ['3_0.gz', '9_0.gz']


def test_sample_uses_the_car_speed_and_rejects_a_wide_fix():
  gps = SimpleNamespace(latitude=HOME[0], longitude=HOME[1], horizontalAccuracy=3., speed=9.)

  class Messages(dict):
    valid = alive = {'carState': True, 'livePose': True}
    logMonoTime = {'gpsLocation': 5}

  sm = Messages(gpsLocation=gps, carState=SimpleNamespace(vEgo=10.), livePose=SimpleNamespace(angularVelocityDevice=SimpleNamespace(z=.1)))
  sample = scene_pose.sample(sm, Heading(), lambda _: 'gpsLocation', lambda _: 90.)
  assert sample['speed'] == 10. and sample['heading'] == pytest.approx(math.pi / 2, abs=1e-4) and sample['yawRate'] == .1
  gps.horizontalAccuracy = 40.
  assert scene_pose.sample(sm, Heading(), lambda _: 'gpsLocation', lambda _: 90.) is None


def test_the_position_stays_while_creeping_and_without_reception(monkeypatch):
  clock = [100.]
  monkeypatch.setattr(scene_pose, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
  gps = SimpleNamespace(latitude=HOME[0], longitude=HOME[1], horizontalAccuracy=3., speed=9.)
  car = SimpleNamespace(vEgo=9.)

  class Messages(dict):
    valid = alive = {'carState': True, 'livePose': True}
    logMonoTime = {'gpsLocation': int(100e9)}

  sm = Messages(gpsLocation=gps, carState=car, livePose=SimpleNamespace(angularVelocityDevice=SimpleNamespace(z=0.)))
  heading, source, course = Heading(), ['gpsLocation'], [0.]

  def drive(seconds, speed):
    car.vEgo = speed
    for _ in range(round(seconds * 10)):
      clock[0] += .1
      if source[0]:
        gps.latitude += speed * .1 / scene_pose.DEGREE
        sm.logMonoTime['gpsLocation'] = int(clock[0] * 1e9)
      row = scene_pose.sample(sm, heading, lambda _: source[0], lambda _: course[0])
      assert row is not None
    return row

  drive(1, 9.)
  course[0] = None  # too slow for a course in a queue
  assert 'estimated' not in drive(40, 1.5)
  before = gps.latitude
  source[0] = None  # below a viaduct
  row = drive(20, 10.)
  assert row['estimated'] and (row['lat'] - before) * scene_pose.DEGREE == pytest.approx(200, abs=3)
  assert snapshot(row, clock[0])['estimated'] and snapshot(row, clock[0])['age'] < .01
  drive(60, 0.)  # a red light there
  heading.blind = scene_pose.BLIND + 1  # not for ever
  clock[0] += .1
  assert scene_pose.sample(sm, heading, lambda _: None, lambda _: None) is None


def test_places_of_traffic_lights_follow_the_car_and_the_switch(tmp_path, monkeypatch):
  settings = tmp_path / 'web.json'
  monkeypatch.setattr(scene_map, 'CARROT_WEB_SETTINGS_PATH', settings)
  row = {'time': time.monotonic(), 'lat': HOME[0], 'lon': HOME[1], 'heading': 0., 'speed': 0.}

  async def ask(place):
    monkeypatch.setattr(scene_map, 'snapshot', lambda _row, _now: place)
    app = web.Application()
    scene_map.register(app, tmp_path, SimpleNamespace(read=lambda: place))
    async with TestClient(TestServer(app)) as client:
      row = await (await client.get('/api/navigation/scene/signals')).json()
      assert all(kind in ('subway', 'train', 'airport', 'school', 'hospital') for *_, kind in row['places'])
      assert bool(row['places']) == (place is not None)
      return row['signals']

  found = asyncio.run(ask(row))
  assert 5 < len(found) <= 80 and all(abs(lat - HOME[0]) < .01 and abs(lon - HOME[1]) < .01 for lat, lon in found)
  assert asyncio.run(ask(None)) == []
  settings.write_text('{"vision_map_signals": false}')
  assert asyncio.run(ask(row)) == []
