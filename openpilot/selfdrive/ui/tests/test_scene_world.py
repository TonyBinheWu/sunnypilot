import gzip
import json
import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.navigation import scene_world, sceneworldd
from openpilot.selfdrive.ui.onroad import scene_place, scene_world as view

LAT, LON = 25.04, 121.54


def varint(value):
  out = bytearray()
  while value > 127:
    out.append(value & 127 | 128)
    value >>= 7
  out.append(value)
  return bytes(out)


def field(number, value):
  return varint(number << 3) + varint(value) if isinstance(value, int) else varint(number << 3 | 2) + varint(len(value)) + value


def zigzag(value):
  return value << 1 if value >= 0 else -value * 2 - 1


def geometry(points, close):
  commands, last = [], (0, 0)
  for i, point in enumerate(points):
    if i < 2:
      commands.append(9 if i == 0 else (len(points) - 1) << 3 | 2)
    commands += [zigzag(point[0] - last[0]), zigzag(point[1] - last[1])]
    last = point
  return b''.join(varint(c) for c in commands + ([15] if close else []))


def layer(name, features):
  """features: (points, properties)"""
  keys, values, rows = [], [], []
  for points, properties in features:
    tags = []
    for key, value in properties.items():
      keys.append(key)
      values.append(field(7, int(value)) if isinstance(value, bool) else field(1, value.encode()))
      tags += [len(keys) - 1, len(values) - 1]
    rows.append(field(2, field(2, b''.join(varint(t) for t in tags)) + field(4, geometry(points, name != 'streets'))))
  return field(3, field(1, name.encode()) + b''.join(rows) + b''.join(field(3, k.encode()) for k in keys)
               + b''.join(field(4, v) for v in values) + field(5, 4096))


def city():
  """A north-south road through the car, a house on the right, a park on the left."""
  x, y = scene_world.tile_position(LAT, LON)
  tile = math.floor(x), math.floor(y)
  unit = 4096 / (scene_world.CIRCUMFERENCE * math.cos(math.radians(LAT)) / scene_world.TILES)

  def at(east, north):
    return round((x - tile[0]) * 4096 + east * unit), round((y - tile[1]) * 4096 - north * unit)

  def box(e0, n0, e1, n1):
    return [at(e0, n0), at(e1, n0), at(e1, n1), at(e0, n1)]
  data = (layer('streets', [([at(0, -120), at(0, 120)], {'kind': 'secondary'}), ([at(5, -90), at(5, 90)], {'kind': 'subway'}),
                            ([at(-60, 40), at(60, 40)], {'kind': 'primary', 'tunnel': True})])
          + layer('buildings', [(box(15, 20, 30, 40), {}), (box(-2, 60, 2, 70), {})]) + layer('land', [(box(-40, 10, -15, 50), {'kind': 'park'})]))
  return tile, data


@pytest.fixture
def world():
  (x, y), data = city()
  return scene_world.build([scene_world.Tile(data, x, y)], LAT, LON)


def test_roads_buildings_and_parks_are_placed_in_metres(world):
  road = world.flat['road']
  assert len(road) and np.allclose(np.abs(road[:, :, 1]), scene_world.half_width('secondary', False, False), atol=.7)
  assert len(world.flat['curb']) == len(road) and not len(world.flat['water']) and not len(world.flat['bridge'])
  assert np.allclose([world.flat['green'][:, :, 1].min(), world.flat['green'][:, :, 1].max()], [-40, -15], atol=.7)
  assert sorted(set(world.walls[:, 5])) == [1, 2] and len(world.walls) == 8
  assert world.lines[:, 4].max() == pytest.approx(6.6)


def camera(points):
  scale = 740 / (points[..., 1] + 9.5)
  return np.stack((435 + points[..., 0] * scale, 118 + (4 - points[..., 2]) * scale), axis=-1)


def model():
  line = lambda y: NS(x=[0., 50., 100.], y=[y] * 3)  # noqa: E731
  return NS(position=line(0.), laneLines=[line(-1.6), line(1.6)], laneLineProbs=[.9, .9])


def files(tmp_path, world, now, **changes):
  sceneworldd.write_world(world, tmp_path / 'w.npz')
  pose = {'lat': LAT, 'lon': LON, 'heading': 0., 'speed': 0., 'yawRate': 0., 'fix': int(now * 1e9), 'time': now} | changes
  (tmp_path / 'p.json').write_text(json.dumps(pose))
  return view.WorldView(tmp_path / 'w.npz', tmp_path / 'p.json')


def draw(scene, now, **options):
  scene.next_shape = 0
  scene.update(now, (-8.5, -9.5, camera), options.pop('model', model()), night=True, buildings=options.pop('buildings', True))
  return scene.runs


def test_scene_is_drawn_and_no_house_stands_in_the_way(tmp_path, world):
  scene = files(tmp_path, world, 100.)
  runs = draw(scene, 100.)
  assert runs and np.isfinite(scene.points).all()
  assert runs[-1][0] + runs[-1][1] <= len(scene.points) and all(count % 6 == 5 for _, count, _ in runs)
  colors = {tuple(c) if isinstance(c, tuple) else (c.r, c.g, c.b) for _, _, c in runs}
  assert len(colors) > 4
  walls = lambda m: len(scene._walls(lambda p: p, -8.5, -9.5, m)[0])  # noqa: E731
  assert walls(None) > walls(model()) > 0  # the house on the road is left out
  assert len(draw(files(tmp_path, world, 100.), 100., buildings=False)) < len(runs)


def test_an_old_or_missing_position_hides_the_map(tmp_path, world):
  scene = files(tmp_path, world, 100.)
  assert draw(scene, 100.)
  assert not draw(scene, 103.) and scene.pointer is None
  assert draw(files(tmp_path, world, 100.), 100.)
  (tmp_path / 'p.json').write_text('{')
  assert not draw(view.WorldView(tmp_path / 'w.npz', tmp_path / 'p.json'), 100.)
  (tmp_path / 'w.npz').write_bytes(b'damaged')
  assert not draw(view.WorldView(tmp_path / 'w.npz', tmp_path / 'p.json'), 100.)


def test_motion_between_fixes_follows_speed_and_turn():
  pose = scene_place.Pose()
  fix = {'lat': LAT, 'lon': LON, 'heading': 0., 'speed': 10., 'yawRate': 0., 'fix': int(50e9), 'time': 50.}
  first = pose.step(fix, 50.)
  for i in range(1, 11):
    last = pose.step(fix, 50 + i * .05)
  assert (last[0] - first[0]) * scene_world.DEGREE == pytest.approx(5, abs=.3)
  assert pose.step(fix, 53.) is None


def test_road_shift_moves_the_road_under_the_car():
  ends, half = np.array([[[-10., 6.], [10., 6.]]]), np.array([3.6])
  assert scene_place.road_shift(ends, half) == pytest.approx(-(6 - (3.6 - 1.33)))
  assert scene_place.road_shift(np.array([[[0., -10.], [0., 10.]]]), half) == 0
  assert scene_place.road_shift(ends + [0, 20], half) == 0
  # Two carriageways, theirs is nearer; then one road for both directions, where ours is the right half
  two = np.array([[[-50., -6.], [50., -6.]], [[-50., 8.], [50., 8.]]])
  assert scene_place.road_shift(two, np.array([5., 5.]), None, np.array([-1, 1])) == pytest.approx(-(8 - 3.67))
  assert scene_place.road_shift(two[:1] + [0, 8], np.array([5.]), None, np.array([0])) == pytest.approx(-3.5)


def test_quads_are_cut_at_the_near_plane():
  quad = np.array([[[-1., -20., 0.], [1., -20., 0.], [1., 10., 0.], [-1., 10., 0.]], [[0., -30., 0.]] * 4, [[0., 5., 0.]] * 4])
  cut, index = view.clip_near(quad, -8.5)
  assert set(index) == {0, 2} and cut[:, :, 1].min() == pytest.approx(-8.5)


def test_surroundings_use_the_installed_map_then_kept_tiles(tmp_path, monkeypatch):
  (x, y), data = city()
  (tmp_path / 'scene').mkdir()
  surroundings = scene_world.Surroundings(tmp_path)
  assert len(surroundings.update(LAT, LON, 0.).lines) == 0
  (tmp_path / 'scene' / f'{x}_{y}.gz').write_bytes(gzip.compress(data))
  assert surroundings.update(LAT, LON, 10.) is None  # a missing tile is looked for again after a while
  assert len(surroundings.update(LAT, LON, 40.).lines)
  assert surroundings.update(LAT + .0001, LON, 41.) is None
  assert surroundings.update(LAT + .0006, LON, 42.) is not None
  monkeypatch.setattr(scene_world, 'installed', lambda *a: gzip.compress(b'damaged'))
  assert len(scene_world.Surroundings(tmp_path).update(LAT, LON, 0.).lines) == 0


def test_tunnels_of_the_map_are_joined_and_found_ahead(tmp_path):
  x, y = scene_world.tile_position(LAT, LON)
  tile = math.floor(x), math.floor(y)
  unit = 4096 / (scene_world.CIRCUMFERENCE * math.cos(math.radians(LAT)) / scene_world.TILES)

  def at(east, north):
    return round((x - tile[0]) * 4096 + east * unit), round((y - tile[1]) * 4096 - north * unit)

  def around(*extra):
    pieces = [([at(0, 60), at(0, 200)], True), ([at(0, 400), at(0, 200)], True), ([at(0, -120), at(0, 60)], False), *extra]
    data = layer('streets', [(points, {'kind': 'primary'} | ({'tunnel': True} if tunnel else {})) for points, tunnel in pieces])
    return scene_world.build([scene_world.Tile(data, *tile)], LAT, LON)

  world = around()
  assert len(set(world.tunnels[:, 5])) == 1 and not world.tunnels[:, 6].any()
  scene = files(tmp_path, world, 100.)
  draw(scene, 100.)
  assert scene.located and scene.tunnel == (pytest.approx(60, abs=2), pytest.approx(400, abs=2), True)
  place = scene_place.MapPlace(tmp_path / 'w.npz', tmp_path / 'p.json')  # also for a view that does not draw the map
  place.find(100., None)
  assert place.located and place.tunnel == (pytest.approx(60, abs=2), pytest.approx(400, abs=2), True)
  assert set(place.world) == {'origin', 'lines', 'tunnels'}
  scene.hide()
  assert not scene.runs and scene.tunnel
  inside = files(tmp_path, world, 100., lat=LAT + 100 / scene_world.DEGREE)
  draw(inside, 100.)
  assert inside.tunnel[0] == pytest.approx(-40, abs=2) and inside.tunnel[1] == pytest.approx(300, abs=2)
  away = files(tmp_path, world, 100., heading=math.pi)
  draw(away, 100.)
  assert away.located and away.tunnel is None
  beside = files(tmp_path, around(([at(9, 40), at(9, 300)], False)), 100.)
  draw(beside, 100.)
  assert beside.tunnel[2] is False  # the open road runs on next to it
  draw(scene, 103.)
  assert not scene.located and scene.tunnel is None
  assert not len(around(([at(80, 0), at(80, 15)], True)).tunnels[world.tunnels.shape[0]:])  # only the underside of a bridge


def test_a_slow_look_at_the_map_does_not_hold_up_the_position():
  import threading
  import time
  go, written = threading.Event(), []

  class Slow:
    def update(self, lat, lon, now):
      go.wait(5)
      if now > 1:
        raise ValueError('damaged')
      return lat

  gatherer = sceneworldd.Gatherer(Slow(), written.append)
  started = time.monotonic()
  for i in range(5):
    gatherer.update({'lat': i, 'lon': 0}, .1 * i)
  assert time.monotonic() - started < 1 and not written
  go.set()
  gatherer.job.result(5)
  assert written == [0]
  gatherer.update({'lat': 1, 'lon': 0}, 2.)
  gatherer.job.exception(5)
  with pytest.raises(ValueError):
    gatherer.update({'lat': 1, 'lon': 0}, 3.)
  gatherer.update({'lat': 1, 'lon': 0}, 4.)
  assert gatherer.job is None  # a pause after an error
  gatherer.pool.shutdown()


def test_bends_are_written_with_the_surroundings(tmp_path, monkeypatch):
  monkeypatch.setattr(sceneworldd.road_ahead, 'FILE', tmp_path / 'road.json')
  (x, y), data = city()
  tiles, written = {(x, y): scene_world.Tile(data, x, y)}, []
  gatherer = sceneworldd.Gatherer(NS(_tile=lambda i, j, now: tiles.get((i, j)), update=lambda *a: None), written.append)
  gatherer.curves = True
  gatherer.update({'lat': LAT, 'lon': LON, 'heading': 0., 'time': 5.}, 5.)
  gatherer.job.result(5)
  gatherer.pool.shutdown()
  row = json.loads((tmp_path / 'road.json').read_text())
  assert row['time'] == 5. and row['bends'] == [] and gatherer.road.path is not None and not written


def test_no_tunnel_is_judged_from_an_estimated_place(tmp_path, world):
  scene = files(tmp_path, world, 100., estimated=True)
  assert draw(scene, 100.) and not scene.located and scene.tunnel is None


def test_worker_runs_on_the_devices_with_a_scene_whatever_they_show(monkeypatch):
  from openpilot.system.manager import process_config
  shown, hidden = (NS(get=lambda *a, view=view, **k: view, get_bool=lambda _: False) for view in (2, 1))
  curves = NS(get=lambda *a, **k: 1, get_bool=lambda key: key == 'SunnyMapCurve')
  for device, view_setting, started, expected in (('mici', shown, True, True), ('tizi', shown, True, True), ('tici', shown, True, False),
                                                  ('mici', shown, False, False), ('mici', hidden, True, True),
                                                  ('mici', curves, True, True), ('mici', curves, False, False)):
    monkeypatch.setattr(process_config.HARDWARE, 'get_device_type', lambda device=device: device)
    assert process_config.scene_world(started, view_setting, None) is expected
