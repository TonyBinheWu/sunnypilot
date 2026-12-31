"""Painted parking spaces: found from a drawn road through the calibrated cameras, and kept without flashing."""
import base64
import json
from math import cos, sin
from types import SimpleNamespace as NS

import numpy as np
import pytest

from openpilot.selfdrive.ui.onroad import scene_parking as sp

cv2 = pytest.importorskip('cv2')
CELL = .02


def ground(lines, base, paint):
  noise = np.random.default_rng(3)
  size = round(60 / CELL)
  picture = np.clip(base + cv2.resize(noise.normal(0, 14, (200, 200)).astype(np.float32), (size, size)), 0, 255).astype(np.uint8)
  for a, b, width in lines:
    cv2.line(picture, *[(round((y + 30) / CELL), round((x + 30) / CELL)) for x, y in (a, b)], paint, max(1, round(width / CELL)))
  return picture


def camera(lens, pitch=.02, height=1.28):
  focal = 1141.5 if lens == 'road' else 425.
  c, s = cos(pitch), sin(pitch)
  turn = np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
  matrix = np.array([[focal, 0, 672], [0, focal, 380], [0, 0, 1.]]) @ np.array([[0, 1, 0], [0, 0, 1], [1, 0, 0.]]) @ turn
  return matrix, height


def picture(world, lens, x):
  matrix, height = camera(lens)
  from_world = np.array([[1, 0, -x], [0, 1, 0], [0, 0, 1.]]) @ np.array([[0, CELL, -30], [CELL, 0, -30], [0, 0, 1]])
  image = cv2.warpPerspective(world, matrix @ np.diag((1, 1, height)) @ from_world, (1344, 760), borderValue=90)
  image[:395] = 170  # sky
  return cv2.GaussianBlur(image, (3, 3), 0), np.linalg.inv(matrix), height


def drive(lines, base=95, paint=200, steps=14):
  world, parking, shown = ground(lines, base, paint), sp.ParkingMap(), []
  for i in range(steps):
    now, x = i * .5, -6 + i * .5
    parking.move(now, 1., 0.)
    lens = 'road' if i % 2 else 'wide'
    top, seen = sp.ground_picture(*picture(world, lens, x), lens)
    parking.put(sp.painted(top, seen), seen)
    mask, known = parking.around()
    parking.add(sp.find_spaces(mask, known), known, now)
    shown.append(parking.rows())
  return shown


def row(side, count, start=-8., width=2.5, depth=5.3, gap=3.):
  lines = [((start + i * width, side * gap), (start + i * width, side * (gap + depth)), .12) for i in range(count + 1)]
  return [*lines, ((start, side * gap), (start + count * width, side * gap), .12)]


@pytest.mark.parametrize('base,paint', [(95, 200), (35, 90)])
def test_spaces_beside_the_road_are_found_and_stay(base, paint):
  shown = drive(row(1, 6) + row(-1, 6), base, paint)
  numbers = [{number for number, _ in rows} for rows in shown]
  assert len(numbers[-1]) >= 6
  assert all(a <= b for a, b in zip(numbers, numbers[1:], strict=False))  # none goes away again
  for _, corners in shown[-1]:
    sides = [np.hypot(*np.subtract(a, b)) for a, b in zip(corners, corners[1:], strict=False)]
    assert sorted(sides[:2]) == pytest.approx([2.5, 5.3], abs=.5)
    assert min(abs(y) for _, y in corners) == pytest.approx(3., abs=.25)


def test_spaces_along_the_road_and_one_ahead():
  bars = [((x, 2.), (x, 4.3), .12) for x in np.arange(-6, 18, 5.8)]
  assert len(drive([*bars, ((-6, 2.), (17.2, 2.), .12), ((-6, 4.3), (17.2, 4.3), .12)], steps=20)[-1]) >= 2
  ahead = [((5, -1.3), (10.3, -1.3), .12), ((5, 1.3), (10.3, 1.3), .12), ((10.3, -1.3), (10.3, 1.3), .12), ((5, -1.3), (5, 1.3), .12)]
  assert len(drive(ahead)[-1]) == 1


STREET = [((-30, -1.7), (30, -1.7), .12), *[((x, 1.7), (x + 4, 1.7), .12) for x in range(-30, 30, 10)]]


@pytest.mark.parametrize('lines', [
  STREET, [*STREET, *[((8, -3 + .8 * i), (11, -3 + .8 * i), .4) for i in range(9)]],  # a crossing
  [*[((-30, y), (9, y), .12) for y in (-1.4, 1.4, 4.2)], ((9, -1.4), (9, 4.2), .3)],  # narrow lanes at a stop line
  [((5, -1.5), (9, -1.5), .12), ((5, 1.5), (9, 1.5), .12), ((9, -3), (9, 3.), .3)], []])
def test_roads_without_spaces_show_none(lines):
  assert not any(drive(lines))


def test_screen_moves_with_the_car_and_survives_gaps(tmp_path):
  path, corners = tmp_path / 'spaces.json', [[6., 3.], [6., 8.], [8.5, 8.], [8.5, 3.]]
  screen = sp.ParkingSpaces(path)
  assert screen.update(10., 1., 0.) == {}
  path.write_text(json.dumps({'stamp': 10., 'spaces': [[4, corners]]}))
  for i in range(1, 41):
    shown = screen.update(10. + i * .05, 1., 0.)
    assert i < 3 or list(shown) == [4]
  assert shown[4][0][0] == pytest.approx(4., abs=.05)
  path.write_text('{')
  assert screen.update(12.2, 1., 0.)
  for i in range(60):
    shown = screen.update(12.3 + i * .05, 1., 0.)
  assert not shown
  path.write_text(json.dumps({'stamp': 16., 'spaces': [[1, [[1e9, 0]] * 4], [2, corners[:3]]]}))
  assert screen.update(16.1, 1., 0.) == {}


def test_only_at_low_speed_with_a_valid_car(tmp_path):
  class SM(dict):
    valid = alive = {'carState': True, 'livePose': True}
  car = NS(canValid=True, canTimeout=False, gearShifter='drive', vEgo=2.)
  sm = SM(carState=car, livePose=NS(angularVelocityDevice=NS(valid=True, z=0.)))
  watch = sp.ParkingWatch(tmp_path / 'p.json')
  matrix, height = camera('road')
  buf = NS(data=np.full(1344 * 760, 90, np.uint8), width=1344, height=760, stride=1344)
  watch.tick(sm, 1.)
  assert watch.picture(buf, np.linalg.inv(matrix), height, 'road', 1.) is not None
  assert watch.picture(buf, np.linalg.inv(matrix), height, 'road', 1.1) is None  # not every picture
  car.vEgo = 12.
  watch.tick(sm, 2.)
  assert watch.picture(buf, np.linalg.inv(matrix), height, 'road', 2.) is None
  car.gearShifter, car.vEgo = 'reverse', 1.
  watch.tick(sm, 2.4)
  watch.map.reset()
  watch.tick(sm, 2.5)
  watch.tick(sm, 3.5)
  assert watch.map.place[0] < -.4


def cells(seen):
  return np.unpackbits(np.frombuffer(base64.b64decode(seen['bits']), np.uint8)).reshape(sp.SEEN, sp.SEEN) > 0


def at(seen, forward, right):
  """Whether the place this far from the camera was seen, the way the cockpit looks it up."""
  x, y, yaw = seen['pose']
  ground = x + forward * cos(yaw) - right * sin(yaw), y + forward * sin(yaw) + right * cos(yaw)
  row, column = (int(np.floor(v / sp.SEEN_STEP + sp.SEEN / 2)) for v in ground)
  return bool(cells(seen)[row, column])


def test_ground_behind_is_only_known_where_a_camera_saw_it(tmp_path):
  watch, seen = sp.ParkingWatch(tmp_path / 'p.json'), np.zeros((round((sp.AHEAD[1] - sp.AHEAD[0]) / sp.STEP), round(2 * sp.SIDE / sp.STEP)), bool)
  seen[:, 100:300] = True  # 4 m to each side
  for i in range(41):  # 10 m ahead, a picture on the first 5 m only
    watch.map.move(i * .25, 1., 0.)
    if i <= 20:
      watch.map.put(np.zeros(seen.shape, np.uint8), seen)
  known = watch.seen(10.)
  assert at(known, 2., 0.) and at(known, -5., 2.)
  assert not at(known, 9.5, 0.) and not at(known, -2., 6.) and not at(known, -10.5, 0.)
  watch.map.move(10.5, 0., 0.)
  for i in range(200):
    watch.map.move(11. + i * .5, 0., 0.)
  assert not cells(watch.seen(111.)).any()  # forgotten


def test_seen_ground_turns_with_the_car(tmp_path):
  path, bits = tmp_path / 'p.json', base64.b64encode(np.packbits(np.eye(sp.SEEN, dtype=bool)).tobytes()).decode()
  screen = sp.ParkingSpaces(path)
  path.write_text(json.dumps({'stamp': 10., 'spaces': [], 'seen': {'bits': bits, 'pose': [1., 2., 0.]}}))
  screen.update(10., -1., 0.)
  for i in range(1, 21):
    screen.update(10. + i * .1, -1., .2)
  x, y, yaw = screen.seen['pose']
  assert (x, yaw) == (pytest.approx(-.95, abs=.03), pytest.approx(-.4)) and y == pytest.approx(2.39, abs=.03)
  for i in range(30):
    screen.update(12.1 + i * .1, 0., 0.)
  assert screen.seen is None
  for bad in ({'bits': bits[:8], 'pose': [0, 0, 0]}, {'bits': bits, 'pose': [0, 0]}, {'bits': bits, 'pose': [0, 0, 1e9]}, {'bits': 'x!', 'pose': [0, 0, 0]}):
    path.write_text(json.dumps({'stamp': 16., 'spaces': [], 'seen': bad}))
    screen.update(16.1, 0., 0.)
    assert screen.seen is None
